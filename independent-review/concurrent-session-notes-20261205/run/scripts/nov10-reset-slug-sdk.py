"""Run the public reset hook with a real HTTP call to the same local model."""

import json
import sys
from pathlib import Path
from urllib.request import Request, urlopen

from memory_core.consolidation.artifact_provenance import MemoryArtifactProvenanceStore
from memory_core.client import Memory
from memory_core.config import MemoryConfig
from memory_core.flags import FeatureFlags
from memory_core.host import HostKit, SessionState


def main():
    root, base_url = Path(sys.argv[1]), sys.argv[2]
    inputs = json.load(sys.stdin)
    workspace = root / 'sdk-workspace'
    workspace.mkdir()
    transcript = root / 'sdk-session.jsonl'
    transcript.write_text(''.join(json.dumps(event) + '\n' for event in inputs['events']), encoding='utf-8')
    config = MemoryConfig(workspace_dir=workspace, store_path=root / 'sdk-index.sqlite',
                          flags=FeatureFlags(vector_search=False))
    memory = Memory.from_workspace(workspace, config=config, initialize=False)
    provenance = MemoryArtifactProvenanceStore(root / 'sdk-trust.sqlite')
    kit = HostKit(memory, now_ms=lambda: inputs['nowMs'], timezone='UTC', artifact_provenance=provenance)
    def request_slug(prompt):
        body = {'model': inputs['model'], 'messages': [{'role': 'user', 'content': prompt}], 'stream': False}
        request = Request(base_url + '/chat/completions', data=json.dumps(body).encode(),
                          headers={'Content-Type': 'application/json'})
        with urlopen(request, timeout=10) as response:
            return json.load(response)['choices'][0]['message']['content']
    ending = SessionState.new(session_key=inputs['sessionKey'], session_id=inputs['sessionId'])
    result = kit.on_new_session(ending, command='reset', session_id='next', session_file=transcript,
                                source='cli', slug_generator=request_slug)
    note = workspace / result.saved.rel_path
    print(json.dumps({'notes': [{'name': note.name, 'content': note.read_bytes().decode('utf-8')}]}))


if __name__ == '__main__':
    main()
