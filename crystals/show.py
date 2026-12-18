"""python3 show.py JOB_DIR/TRIAL [chars] : prints one game readably"""
import json, sys
n = int(sys.argv[2]) if len(sys.argv) > 2 else 1500
for l in open(sys.argv[1] + '/agent/claude-code.txt', errors='replace'):
    try: e = json.loads(l)
    except ValueError: continue
    if e.get('type') == 'system' and e.get('subtype') == 'init': print('TOOLS', e.get('tools'), 'MODEL', e.get('model'))
    if e.get('type') in ('assistant', 'user'):
        for b in (e['message'].get('content') or []) if isinstance(e['message'].get('content'), list) else []:
            t = b.get('type')
            if t == 'thinking': print('\n[THINK]', b.get('thinking', '')[:n])
            if t == 'text': print('\n[SAY]', b['text'][:n])
            if t == 'tool_use': print('\n[TOOL]', b['name'], json.dumps(b['input'])[:n].replace('\\n', '\n'))
            if t == 'tool_result': c = b.get('content'); print('[OUT]', (c if isinstance(c, str) else json.dumps(c))[:n])
    if e.get('type') == 'result': print('RESULT', {k: e.get(k) for k in ('num_turns', 'duration_ms', 'total_cost_usd', 'is_error')})
