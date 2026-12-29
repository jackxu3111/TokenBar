"""Run through SSH stdin. Return only pseudonymous usage, no message content."""
import collections
import datetime
import hashlib
import json
from pathlib import Path
import re
import sys

def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()[:16]

def export(home):
    records = {}
    counts = collections.Counter()
    patterns = [('claude','.claude/projects/**/*.jsonl'),('agy','.gemini/antigravity*/brain/*/.system_generated/logs/transcript_full.jsonl'),
                ('agy','.gemini/antigravity*/brain/*/.system_generated/logs/chunks/transcript_full/*.jsonl')]
    for app,pattern in patterns:
        for path in sorted(home.glob(pattern)):
            # Byte chunks can split a UTF-8 character. Prefer the complete transcript.
            if app == 'agy' and path.parent.name == 'transcript_full' and (path.parents[2]/'transcript_full.jsonl').is_file():
                continue
            if path.is_symlink():
                continue
            counts[app+'_files'] += 1
            with path.open('rb') as stream:
                for line in stream:
                    if (b'"usage"' if app == 'claude' else b'PLANNER_RESPONSE') not in line:
                        continue
                    try:
                        x = json.loads(line)
                        if app == 'claude':
                            if x.get('type') != 'assistant':
                                continue
                            msg=x.get('message') or {}
                            u=msg.get('usage')
                            if not u or msg.get('model') == '<synthetic>':
                                continue
                            sid,key,model,when=x['sessionId'],msg['id'],msg['model'],x['timestamp']
                            nums=[u.get(k,0) for k in ('input_tokens','output_tokens','cache_read_input_tokens','cache_creation_input_tokens')]
                        else:
                            if x.get('type') != 'PLANNER_RESPONSE':
                                continue
                            sid=path.parents[4 if path.parent.name=='transcript_full' else 2].name
                            key,model,when=x['step_index'],x['model'],x['created_at']
                            nums=[x.get(k,0) for k in ('input_tokens','output_tokens','cache_read_tokens')]+[0]
                        if not any(nums):
                            continue
                        if not re.fullmatch(r'[\w./:@+\-]{1,140}',model) or not all(isinstance(n,int) and n>=0 for n in nums):
                            raise ValueError()
                        t=int(datetime.datetime.fromisoformat(when.replace('Z','+00:00')).timestamp())
                        k=digest(f'{app}:{sid}:{key}')
                        counts[app+'_fragments']+=1
                        if k not in records or t>=records[k][0]:
                            records[k]=[t,digest(sid),model,*nums,app]
                    except (ValueError,KeyError,TypeError,AttributeError):
                        counts[app+'_invalid']+=1
    return dict(counts=counts,events=records)

if __name__=='__main__':
    json.dump(export(Path.home()),sys.stdout)
