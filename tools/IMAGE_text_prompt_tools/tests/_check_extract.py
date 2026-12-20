import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import image_text_prompt_tools as m

FIX = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
for fn in sorted(os.listdir(FIX)):
    p = os.path.join(FIX, fn)
    data = m.extract_image_generation_data(p)
    print(f"{fn}: source={data['source']} prompt={len(data['prompt'])}ch neg={len(data['negative_prompt'])}ch params_tail={data['params_tail'][:60]!r}")
    if data['civitai_metadata']:
        cm = data['civitai_metadata']
        print(f"   json keys: {sorted(cm.keys())[:8]}")
        print(f"   seed={cm.get('seed')} steps={cm.get('steps')} prompt-in-json={len(cm.get('prompt',''))}ch")
        print(f"   prompt starts: {data['prompt'][:80]!r}")
