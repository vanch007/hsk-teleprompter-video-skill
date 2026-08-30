# Security Trust Report

- OK: `True`
- Scanned files: `14`
- Scripts: `3`
- Internal script modules: `1`
- Secret findings: `0`
- Network-capable scripts: `1`
- Network policy covered scripts: `1`
- Network policy missing scripts: `0`
- File-write scripts: `3`
- Permission approvals: `3 / 3`
- Permission approval gaps: `0`
- CLI help smoke checked: `2`
- CLI help smoke failures: `0`
- Interactive scripts: `0`
- Package hash scope: `source-contract-without-generated-reports`
- Package hash files: `14`
- Package SHA256: `fb84f9a9714dc55bdce47f146bf8ade75880c56e75a52bbb74a1f7d0bde0582b`

## Failures

- None

## Warnings

- None

## Dependency Evidence

- Files: `requirements.txt`
- Pinned entries: `0`
- Unpinned entries: `0`

## Network Policy

- Policy file: `security/network_policy.json`
- Present: `True`
- Covered scripts: `1`
- Missing scripts: `none`
- Mismatches: `0`

## Permission Governance

- Policy file: `security/permission_policy.json`
- Present: `True`
- Required capabilities: `file_write, network, subprocess`
- Approved capabilities: `file_write, network, subprocess`
- Missing approvals: `none`
- Invalid approvals: `none`
- Expired approvals: `none`

## CLI Help Smoke

- Enabled: `True`
- Timeout seconds: `5.0`
- Checked scripts: `2`
- Passed scripts: `2`
- Failed scripts: `none`

## Script Surface

| Script | Interface | Declared | Argparse | Main Guard | Input | Network | File Write | Subprocess | Reason |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| scripts/banana_pro.py | cli | False | True | True | False | True | True | False | Default CLI classification; add SCRIPT_INTERFACE for internal modules. |
| scripts/hsk_teleprompter.py | cli | False | True | True | False | False | True | True | Default CLI classification; add SCRIPT_INTERFACE for internal modules. |
| scripts/teleprompter_renderer.py | internal-module | True | False | False | False | False | True | True | Imported by hsk_teleprompter.py for deterministic preview and MP4 rendering. |
