"""Two-tier atomic request replay with LRU and deferred block priority."""
import numpy as np
from numba import njit

POLICIES = ('LRU', 'Compaction', 'Extended')
EVENTS = ('compaction', 'dropped_turns', 'tool_result', 'observation_masking')


@njit(cache=True, inline='always')
def detach(block, level, prev, next_, head, tail, count):
    left, right = prev[block], next_[block]
    if left == -1:
        head[level] = right
    else:
        next_[left] = right
    if right == -1:
        tail[level] = left
    else:
        prev[right] = left
    count[level] -= 1


@njit(cache=True, inline='always')
def append(block, level, prev, next_, head, tail, count):
    left = tail[level]
    prev[block], next_[block] = left, -1
    if left == -1:
        head[level] = block
    else:
        next_[left] = block
    tail[level] = block
    count[level] += 1


@njit(cache=True)
def heap_up(heap, level, index, stamps, pos):
    block = heap[level, index]
    while index:
        parent = (index-1)//2
        parent_block = heap[level, parent]
        if stamps[parent_block] <= stamps[block]:
            break
        heap[level, index], pos[parent_block] = parent_block, index
        index = parent
    heap[level, index], pos[block] = block, index
    return index


@njit(cache=True)
def mark(block, level, tag, marks, heap, sizes, stamps, positions):
    if marks[block] != 0:
        return False
    index = sizes[level]
    heap[level, index], marks[block] = block, tag
    sizes[level] += 1
    heap_up(heap, level, index, stamps, positions)
    return True


@njit(cache=True)
def unmark(block, level, marks, heap, sizes, stamps, positions):
    tag = marks[block]
    if tag == 0:
        return tag
    marks[block] = 0
    index = positions[block]
    end = sizes[level] - 1
    sizes[level] = end
    if index != end:
        heap[level, index] = heap[level, end]
        index = heap_up(heap, level, index, stamps, positions)
        item = heap[level, index]
        child = 2*index+1
        while child < end:
            if child+1 < end and stamps[heap[level, child+1]] < stamps[heap[level, child]]:
                child += 1
            child_block = heap[level, child]
            if stamps[item] <= stamps[child_block]:
                break
            heap[level, index], positions[child_block] = child_block, index
            index = child
            child = 2*index+1
        heap[level, index], positions[item] = item, index
    return tag


@njit(cache=True)
def send_down(block, dram, stamp, tier, marks, heap, sizes, stamps, positions,
              prev, next_, head, tail, count, breakdown):
    evicted = count[2] == dram
    if evicted:
        victim = heap[2,0] if sizes[2] else head[2]
        detach(victim,2,prev,next_,head,tail,count)
        if marks[victim]:
            removed = unmark(victim,2,marks,heap,sizes,stamps,positions)
            breakdown[removed,3] += 1
        tier[victim] = 0
    append(block,2,prev,next_,head,tail,count)
    tier[block], stamps[block] = 2, stamp
    return evicted


@njit(cache=True,nogil=True)
def replay(blocks, requests, action_codes, candidates, size, hbm, dram, policy):
    """Base row: offset, length, tokens, action offset and count. Delta rows add shared length and stream ID."""
    prev = np.empty(size,np.int32)
    next_ = np.empty(size,np.int32)
    tier = np.zeros(size,np.uint8)
    marks = np.zeros(size,np.uint8)
    # The indexed heaps implement exactly 'oldest stamped resident flagged block'.
    positions = np.empty(size,np.int32)
    stamps = np.empty(size,np.int64)
    heap = np.empty((3,max(hbm,dram)),np.int32)
    sizes = np.zeros(3,np.int32)
    head = np.full(3,-1,np.int32)
    tail = np.full(3,-1,np.int32)
    count = np.zeros(3,np.int32)
    stamp = 0
    results = np.zeros((len(requests),4),np.int64)  # HBM hits, DRAM hits, writes, capacity evictions
    breakdown = np.zeros((len(EVENTS)+1,5),np.int64)  # events, marked resident, HBM skipped, DRAM removed, revoked
    delta_encoded = requests.shape[1] == 7
    storage = np.empty(0,np.int32)
    starts = np.empty(0,np.int64)
    if delta_encoded:
        lengths=np.zeros(requests[:,6].max()+1,np.int64)
        for slot in range(len(requests)):
            stream=requests[slot,6]
            lengths[stream]=max(lengths[stream],requests[slot,1])
        starts=np.cumsum(lengths)-lengths
        storage=np.empty(lengths.sum(),np.int32)
    for slot in range(len(requests)):
        offset,length,_,action_start,action_count = requests[slot,:5]
        if delta_encoded:
            shared, stream = requests[slot,5],requests[slot,6]
            at = starts[stream]
            for i in range(shared,length):
                storage[at+i]=blocks[offset+i-shared]
            prompt=storage[at:at+length]
        else:
            prompt=blocks[offset:offset+length]
        tag = action_codes[slot]
        if tag and (policy==2 or (policy==1 and tag==1)):
            breakdown[tag,0] += 1
            for index in range(action_start,action_start+action_count):
                block = candidates[index]
                level = tier[block]
                if level and mark(block,level,tag,marks,heap,sizes,stamps,positions):
                    breakdown[tag,1] += 1
        missed = False
        for block in prompt:
            level = tier[block]
            if level:
                if not missed:
                    results[slot,level-1] += 1
                if marks[block]:
                    used = unmark(block,level,marks,heap,sizes,stamps,positions)
                    breakdown[used,4] += 1
                detach(block,level,prev,next_,head,tail,count)
            else:
                missed = True
        spill = max(0,length-hbm)
        needed = max(0,count[1]+length-spill-hbm)
        for _ in range(needed):
            victim = heap[1,0] if sizes[1] else head[1]
            detach(victim,1,prev,next_,head,tail,count)
            if marks[victim]:
                removed = unmark(victim,1,marks,heap,sizes,stamps,positions)
                breakdown[removed,2] += 1
                tier[victim] = 0
                continue
            results[slot,3] += send_down(victim,dram,stamp,tier,marks,heap,sizes,stamps,positions,
                                        prev,next_,head,tail,count,breakdown)
            stamp += 1
            results[slot,2] += 1
        # A request larger than HBM gets one snapshot lookup. Its oldest blocks
        # then spill through the same exclusive DRAM write path.
        for index in range(spill):
            results[slot,3] += send_down(prompt[index],dram,stamp,tier,marks,heap,sizes,stamps,positions,
                                        prev,next_,head,tail,count,breakdown)
            stamp += 1
            results[slot,2] += 1
        for index in range(spill,length):
            block = prompt[index]
            append(block,1,prev,next_,head,tail,count)
            tier[block], stamps[block] = 1, stamp
            stamp += 1
        assert count[1] <= hbm and count[2] <= dram
    return results,breakdown


@njit(cache=True)
def dense_codes(blocks, requests, scope, candidates, max_native, scope_count):
    """Map sparse publisher IDs independently in each provider/model scope."""
    page_size = 1024
    routes = np.full((scope_count,max_native//page_size+1),-1,dtype=np.int32)
    pages = [np.zeros(page_size,dtype=np.int32)]
    current = 1
    for i in range(len(requests)):
        off,n,_,start,actions=requests[i,:5]
        shared=requests[i,5] if requests.shape[1]==7 else 0
        s=scope[i]
        for use in range(2):
            dest,begin,end=(blocks,off,off+n-shared) if use==0 else (candidates,start,start+actions)
            for j in range(begin,end):
                b=dest[j]
                a,r=b//page_size,b%page_size
                page=routes[s,a]
                if page<0:
                    page=len(pages)
                    pages.append(np.zeros(page_size,dtype=np.int32))
                    routes[s,a]=page
                code=pages[page][r]
                if not code:
                    code=current
                    pages[page][r]=code
                    current+=1
                dest[j]=code-1
    return current-1


@njit(cache=True)
def shared_prefix(before, after):
    bound=min(len(before),len(after))
    for i in range(bound):
        if before[i]!=after[i]:
            return i
    return bound
