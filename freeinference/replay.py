"""Replay the frozen FreeInference 16-token release in its weekly namespaces."""
import argparse
from hashlib import file_digest
from contextlib import contextmanager
import gzip
from io import BufferedReader, BytesIO
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import numpy as np
import orjson
import zstandard

from simulator import replay, dense_codes, shared_prefix

KINDS={'compaction':1,'dropped_turns':2,'tool_result':3}
STRUCTURE=re.compile(rb'"[^"\\]*(?:\\.[^"\\]*)*"|[][{}]',re.DOTALL)
PROPERTY_VALUE=re.compile(rb'\s*:\s*("[^"\\]*(?:\\.[^"\\]*)*")',re.DOTALL)
PROPERTY=re.compile(rb'\s*:')
ROOT_ID=re.compile(rb'"session_id"\s*:\s*("[^"]+")')


def large_requests(line):
    """Frame request objects without decoding the enclosing multi-GB session object."""
    frames, owners = [], []
    for m in STRUCTURE.finditer(line):
        syntax=m.group()
        if syntax in (b'{',b'['):
            frames.append([syntax,m.start(),False])
        elif syntax in (b'}',b']'):
            if owners and owners[-1][0]==len(frames):
                owners.pop()
            frames.pop()
        elif frames and frames[-1][0]==b'{':
            if syntax==b'"session_id"':
                value=PROPERTY_VALUE.match(line,m.end())
                if value:
                    owners.append((len(frames),orjson.loads(value[1])))
            elif syntax==b'"step"' and not line[frames[-1][1]+1:m.start()].strip():
                frames[-1][2]=True
            elif syntax==b'"tool_calls"' and frames[-1][2] and PROPERTY.match(line,m.end()):
                # The pinned publisher serializes tool_calls last. Nested subagents
                # are scanned below in their own owner frames, never decoded here.
                end=line.rfind(b',',frames[-1][1],m.start())
                assert end>frames[-1][1] and owners
                request=orjson.loads(line[frames[-1][1]:end]+b'}')
                assert 'block_ids' in request and 'step' in request
                yield owners[-1][1],request
                frames[-1][2]=False
    assert not frames and not owners


def normal_requests(root):
    for request in root['requests']:
        yield root['session_id'],request
    for request in root['requests']:
        for tool in request.get('tool_calls') or ():
            if child := tool.get('subagent'):
                yield from normal_requests(child)


def files_by_week(index_path):
    index=json.loads(index_path.read_text(encoding='utf-8'))
    data={}
    for f in sorted(index['files'],key=lambda x:x['path']):
        name=f['path']
        data.setdefault(name.split('/')[1],[]).append(f)
    assert len(data)==16 and sum(map(len,data.values()))==119
    return data


@contextmanager
def suffix_buffer(week, scratch, in_memory):
    if in_memory:
        with BytesIO() as buffer:
            yield buffer, lambda: np.frombuffer(buffer.getbuffer(), dtype='<i4')
        return
    with TemporaryDirectory(prefix=week+'_',dir=scratch) as tmp:
        path=Path(tmp)/'blocks.i32'
        with path.open('wb') as output:
            def read():
                output.flush()
                return np.memmap(path,mode='r+',dtype='<i4')
            yield output, read


def replay_week(week,metadata,raw_dir,events_dir,scratch,in_memory):
    from collections import Counter

    action_index={}
    with gzip.open(events_dir/(week+'.jsonl.gz'),'rb') as stream:
        for line in stream:
            sid,step,kind,potential,ids=orjson.loads(line)
            assert (sid,step) not in action_index
            action_index[sid,step]=(kind,potential,np.asarray(ids,dtype=np.int32))
    source_totals=Counter()
    found=Counter()
    candidate_parts=[]
    requests=[]
    scopes={}
    roots=set()
    streams={}
    max_native=0
    block_offset,action_offset=0,0
    with suffix_buffer(week,scratch,in_memory) as (output,read_native):
        for info in metadata:
            file=raw_dir/info['path']
            assert file.stat().st_size==info['size'], file
            with file.open('rb') as raw:
                assert file_digest(raw,'sha256').hexdigest()==info['sha256'], file
            with file.open('rb') as raw, BufferedReader(zstandard.ZstdDecompressor().stream_reader(raw)) as stream:
                for line in stream:
                    if len(line)>32*1024**2:
                        root_id=orjson.loads(ROOT_ID.search(line)[1])
                        feed=large_requests(line)
                        source_totals['large_root_streams']+=1
                    else:
                        root=orjson.loads(line)
                        assert root['week']==week
                        root_id=root['session_id']
                        feed=normal_requests(root)
                        del root
                    del line
                    assert root_id not in roots
                    roots.add(root_id)
                    state={}
                    for sid,request in feed:
                        old=state.get(sid)
                        if old is None:
                            assert sid not in streams
                            streams[sid]=len(streams)
                        stream_id=streams[sid]
                        step=request['step']
                        assert old is None or step>old[0]
                        t=request['start_ms']
                        effective=max(t,old[1]) if old is not None else t
                        source_totals['timestamp_reordered']+=effective!=t
                        scope=(request.get('provider'),request.get('model'))
                        scope_id=scopes.setdefault(scope,len(scopes))
                        tokens=sum(x or 0 for x in request['role_tokens'].values())
                        ids=np.asarray(request.pop('block_ids'),dtype='<i4')
                        count=len(ids)
                        if count:
                            max_native=max(max_native,int(ids.max()))
                            assert int(ids.min())>=0
                        assert tokens//16==count,(week,sid,step,tokens,count)
                        shared=shared_prefix(old[3],ids) if old is not None and old[2]==scope_id else 0
                        state[sid]=(step,effective,scope_id,ids)
                        source_totals['native_block_occurrences']+=count
                        kind=action_count=0
                        if action:=action_index.pop((sid,step),None):
                            raw_kind,potential,allowed=action
                            assert KINDS[request['mutation']['cause']]==raw_kind
                            action_count=len(allowed)
                            found[raw_kind]+=1
                            source_totals['blocked_by_known_refs']+=potential-action_count
                            if action_count:
                                max_native=max(max_native,int(allowed.max()))
                                kind=raw_kind
                                candidate_parts.append(allowed)
                            else:
                                source_totals['no_selectable_blocks']+=1
                        requests.append((effective,sid,step,block_offset,count,tokens,action_offset,action_count,
                                         shared,stream_id,kind,scope_id))
                        output.write(ids[shared:].tobytes())
                        block_offset+=count-shared
                        action_offset+=action_count
        assert not action_index
        print(week,'packed',len(requests),'requests',f'{block_offset:,}','stored suffix IDs',flush=True)
        requests.sort(key=lambda r:(r[0],r[1],r[2]))
        indexed=np.asarray([r[3:10] for r in requests],np.int64)
        scoped=np.asarray([r[-1] for r in requests],np.int32)
        codes=np.asarray([r[-2] for r in requests],np.uint8)
        candidates=np.concatenate(candidate_parts) if candidate_parts else np.empty(0,np.int32)
        native=read_native()
        assert len(candidates)==action_offset and len(native)==block_offset
        size=dense_codes(native,indexed,scoped,candidates,max_native,len(scopes))
        result={}
        for policy,name in enumerate(('LRU','Compaction','Extended')):
            stats,_=replay(native,indexed,codes,candidates,size,43402,135633,policy)
            hbm,dram,writes,evictions=map(int,stats.sum(axis=0))
            result[name] = dict(requests=len(indexed),input_tokens=int(indexed[:,2].sum()),
                                hbm_hits=hbm,dram_hits=dram,dram_writes=writes,dram_evictions=evictions)
        del native
    return result


def main():
    import csv
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('raw_dir',type=Path,help='Dataset root containing release/<week>/traces/.')
    parser.add_argument('events_dir',type=Path,help='Directory containing frozen event sidecars.')
    parser.add_argument('--weeks',nargs='+')
    parser.add_argument('--scratch',type=Path,default=None)
    parser.add_argument('--in-memory',action='store_true',help='Keep packed suffix IDs in RAM.')
    options=parser.parse_args()
    here=Path(__file__).resolve().parent
    sources=files_by_week(here/'shards.json')
    with (here.parent/'results/freeinference-by-week.csv').open(encoding='utf-8-sig',newline='') as stream:
        expected={(row['dataset'],row['policy']):row for row in csv.DictReader(stream)}
    if options.scratch:
        options.scratch.mkdir(parents=True,exist_ok=True)
    for week in options.weeks or sources:
        result=replay_week(week,sources[week],options.raw_dir,options.events_dir,
                           options.scratch,options.in_memory)
        for policy,values in result.items():
            row=expected[week,policy]
            hit=(values['hbm_hits']+values['dram_hits'])*1600/values['input_tokens']
            assert values['requests']==int(row['requests']), (week,policy)
            assert values['input_tokens']==int(row['input_tokens']), (week,policy)
            assert values['dram_writes']==int(row['dram_write_blocks']), (week,policy)
            assert abs(hit-float(row['total_hit_pct']))<1e-10, (week,policy)
        print(json.dumps({week:result}),flush=True)


if __name__=='__main__':
    main()
