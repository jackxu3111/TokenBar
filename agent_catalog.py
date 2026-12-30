"""Read-only CLI discovery for desktop settings."""
import os
from pathlib import Path
import sys


# Display names and executable aliases for the Orca 1.4.326 agent picker.
# Presence of a command alone never qualifies an agent for token accounting.
COMMANDS = {
    'Claude Code': ('claude',),
    'Claude Agent Teams': ('orca', 'orca-dev', 'orca-ide'),
    'CodeBuddy': ('codebuddy', 'cbc'),
    'OpenClaude': ('openclaude',),
    'Codex': ('codex',),
    'Devin': ('devin',),
    'Ante': ('ante',),
    'Trae': ('traecli',),
    'Muse': ('muse',),
    'DeepSeek Harness': ('dsh-tui', 'dst'),
    'Reasonix': ('reasonix',),
    'ZCode': ('zcode',),
    'Autohand Code': ('autohand',),
    'OpenCode': ('opencode',),
    'OpenCode 2': ('opencode2',),
    'MiMo Code': ('mimo',),
    'MiniMax Code': ('mcode',),
    'Pi': ('pi',),
    'OMP': ('omp',),
    'Prime Agent': ('prime-agent',),
    'Qoder CLI': ('qodercli', 'qoder'),
    'Qoder CLI China': ('qoderclicn', 'qodercn'),
    'Gemini CLI': ('gemini',),
    'Antigravity': ('agy',),
    'Aider': ('aider',),
    'Goose': ('goose',),
    'Amp': ('amp',),
    'Kilocode': ('kilo',),
    'Kiro': ('kiro-cli',),
    'Charm': ('crush',),
    'Auggie': ('auggie',),
    'Cline': ('cline',),
    'Codebuff': ('codebuff',),
    'Freebuff': ('freebuff',),
    'Command Code': ('command-code',),
    'Continue': ('cn',),
    'Cursor': ('cursor-agent',),
    'Droid': ('droid',),
    'Kimi': ('kimi', 'kimi-code'),
    'Mistral Vibe': ('vibe', 'mistral-vibe'),
    'Qwen Code': ('qwen',),
    'Rovo Dev': ('acli',),
    'Hermes': ('hermes',),
    'OpenClaw': ('openclaw',),
    'GitHub Copilot': ('copilot',),
    'Grok': ('grok',),
    'Jcode': ('jcode',),
}

TOKEN_APPS = {
    'Claude Code': 'claude', 'CodeBuddy': 'codebuddy', 'Codex': 'codex', 'Muse': 'muse',
    'ZCode': 'zcode', 'OpenCode': 'opencode', 'MiniMax Code': 'minimax-code', 'Pi': 'pi',
    'OMP': 'omp', 'Qoder CLI': 'qoder', 'Qoder CLI China': 'qoder', 'Gemini CLI': 'gemini',
    'Antigravity': 'agy', 'Kimi': 'kimi', 'Mistral Vibe': 'mistral-vibe', 'OpenClaw': 'openclaw',
    'GitHub Copilot': 'copilot', 'Grok': 'grokbuild',
}


def command_catalog(home, detected, recorded):
    roots = [Path(s) for s in os.get_exec_path() if s and Path(s).is_absolute()]
    if sys.platform == 'win32':
        roots.extend([home/'AppData/Roaming/npm', home/'.local/bin', home/'scoop/shims'])
        extensions = ('.exe', '.cmd', '.bat', '.com')
    else:
        roots.extend([Path('/opt/homebrew/bin'), Path('/usr/local/bin'), home/'.local/bin',
                      home/'.npm-global/bin', home/'.bun/bin', home/'.grok/bin', home/'.opencode/bin',
                      home/'.qoder/entry', home/'.qoder-cn/entry', Path('/Applications/Orca.app/Contents/Resources/bin')])
        extensions = ('',)
    roots = [p for p in dict.fromkeys(roots) if not p.as_posix().startswith(('//', '/net/', '/Network/'))]

    def found(command):
        for parent in roots:
            for suffix in extensions:
                path = parent / (command + suffix)
                if os.access(path, os.X_OK) and path.is_file():
                    return True
        return False

    result = []
    for name, commands in COMMANDS.items():
        binary = next((cmd for cmd in commands if found(cmd)), None)
        if name == 'DeepSeek Harness' and not found('dsh'):
            binary = None
        if name == 'Claude Agent Teams' and (sys.platform == 'win32' or not found('claude')):
            binary = None
        app = TOKEN_APPS.get(name)
        status = '未接入 Token' if not app else '支持 Token · 暂无日志'
        if app == 'qoder':
            status = '两版合计 · 支持 Token'
        elif app in detected:
            status = '本机日志'
        elif app in recorded:
            status = '有历史记录'
        result.append(dict(name=name, command=binary or commands[0], found=bool(binary), status=status))
    return sorted(result, key=lambda item: (not item['found'], item['name'].lower()))
