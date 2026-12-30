"""Read-only CLI discovery and local account quota queries for desktop settings."""
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
import urllib.request

QUOTA_HTTP_TIMEOUT = 2.5
QUOTA_CACHE_TTL = 600
QUOTA_FAILURE_TTL = 300
QUOTA_KEYCHAIN_BACKOFF = 21600
CODEX_LOG_TAIL_BYTES = 256 * 1024
CODEX_LOG_MAX_FILES = 50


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

PROVIDERS = {
    'claude': 'Claude Code', 'codex': 'Codex', 'gemini': 'Gemini', 'opencode-go': 'OpenCode Go',
    'kimi': 'Kimi', 'minimax': 'MiniMax', 'grok': 'Grok', 'antigravity': 'Antigravity',
    'cursor': 'Cursor', 'copilot': 'GitHub Copilot', 'zcode': 'GLM Coding Plan', 'muse': 'Muse',
    'mistral-vibe': 'Mistral Vibe',
}
WINDOWS = {
    'session': '会话', 'weekly': '每周', 'monthly': '每月', 'mcp': 'MCP', 'plan': '套餐',
    'fableWeekly': 'Fable 每周', 'AIC': 'AIC', 'Chat': 'Chat', 'Completions': 'Completions',
    'gemini-5h': 'Gemini 5h', 'gemini-weekly': 'Gemini 每周', '3p-5h': '第三方 5h',
    '3p-weekly': '第三方每周', 'Cursor Models': 'Cursor 模型', 'Other Models': '其他模型',
    'On-demand': '按需',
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


# Maps quota provider display names (also used by the legacy Orca readings store)
# to the TokenBar agent identifiers and the config directories that prove an agent
# is set up on this machine.
QUOTA_APPS = {
    'Claude Code': 'claude', 'Codex': 'codex', 'Gemini': 'gemini',
    'OpenCode Go': 'opencode', 'Kimi': 'kimi', 'MiniMax': 'minimax-code',
    'Grok': 'grokbuild', 'Antigravity': 'agy', 'Cursor': 'cursor',
    'GitHub Copilot': 'copilot', 'GLM Coding Plan': 'zcode', 'Muse': 'muse',
    'Mistral Vibe': 'mistral-vibe', 'DeepSeek API': 'deepseek',
}
QUOTA_CONFIGS = {
    'claude': ('.claude', '.claude.json'),
    'codex': ('.codex',),
    'gemini': ('.gemini',),
    'opencode': ('.config/opencode', '.local/share/opencode', 'Library/Application Support/opencode',
                 'AppData/Roaming/opencode', 'AppData/Local/opencode'),
    'kimi': ('.kimi', '.kimi-code'),
    'minimax-code': ('.minimax',),
    'grokbuild': ('.grok',),
    'agy': ('.antigravity_tools', '.antigravity-ide', '.gemini/antigravity',
            'Library/Application Support/Antigravity', 'AppData/Roaming/Antigravity'),
    'cursor': ('.cursor', '.cursor_info'),
    'copilot': ('.copilot', '.config/github-copilot'),
    'zcode': ('.zcode',),
    'muse': ('.local/share/muse', 'Library/Application Support/Muse', 'AppData/Roaming/Muse'),
    'mistral-vibe': ('.vibe',),
}
GAP_STATUSES = {
    'MiniMax': '暂无可用的账户额度',
    'Cursor': '暂无可用的账户额度',
    'GitHub Copilot': '暂无可用的账户额度',
    'Mistral Vibe': '暂无可用的账户额度',
    'GLM Coding Plan': '暂无可用的账户额度',
    'DeepSeek API': '预付余额查询尚未接入',
}


def quota_providers(home, detected, recorded):
    """Return quota services for agents configured and used on this machine only."""
    apps = set(detected) | set(recorded)
    return [name for name, app in QUOTA_APPS.items()
            if app in apps and any((home / item).exists() for item in QUOTA_CONFIGS.get(app, ()))]


def _reading(name, window, used, ts, zone, now, reset=None):
    if type(used) not in (int, float) or not 0 <= used <= 100:
        return None
    if not now - 14 * 86400 <= ts <= now + 300:
        return None
    return dict(name=name, window=window, used=round(used), _ts=ts, _reset=reset,
                sampled=dt.datetime.fromtimestamp(ts, zone).strftime('%m-%d %H:%M'),
                stale=now - ts > 3600)


def _http_json(url, headers=None, timeout=QUOTA_HTTP_TIMEOUT):
    try:
        request = urllib.request.Request(url, headers=dict(headers or {}))
        with urllib.request.urlopen(request, timeout=timeout) as response:
            if getattr(response, 'status', 200) != 200:
                return None
            raw = response.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            return None
        return json.loads(raw.decode('utf-8', 'replace'))
    except (OSError, ValueError, TypeError, AttributeError):
        return None


def _load_quota_cache(cache_path):
    if cache_path is None:
        return {}
    path = Path(cache_path)
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 256 * 1024:
            return {}
        obj = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError, RecursionError):
        return {}
    if not isinstance(obj, dict) or type(obj.get('version')) is not int or obj.get('version') != 1:
        return {}
    providers = obj.get('providers')
    return dict(providers) if isinstance(providers, dict) else {}


def _save_quota_cache(cache_path, providers):
    if cache_path is None:
        return
    path = Path(cache_path)
    tmp = path.with_name(f'.quota_cache.{os.getpid()}.tmp')
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps({'version': 1, 'providers': providers}, ensure_ascii=False), encoding='utf-8')
        if os.name == 'posix':
            os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass


def _serialize_readings(records):
    return [dict(window=r['window'], used=r['used'], ts=r['_ts'], reset=r.get('_reset')) for r in records]


def _hydrate_cached(name, entry, zone, now):
    if not isinstance(entry, dict) or not isinstance(entry.get('readings'), list):
        return []
    result = []
    for item in entry['readings']:
        if not isinstance(item, dict):
            continue
        window = item.get('window')
        used = item.get('used')
        ts = item.get('ts')
        reset = item.get('reset')
        if not isinstance(window, str) or not window or type(ts) is not int:
            continue
        if reset is not None and (type(reset) is not int or reset <= now):
            continue
        record = _reading(name, window, used, ts, zone, now, reset=reset)
        if record:
            result.append(record)
    return result


def _cache_is_fresh(entry, now):
    if not isinstance(entry, dict):
        return False
    checked_at = entry.get('checked_at')
    if type(checked_at) is not int or checked_at > now:
        return False
    age = now - checked_at
    if entry.get('ok') is True:
        if age >= QUOTA_CACHE_TTL:
            return False
        if age >= 60 and isinstance(entry.get('readings'), list):
            for item in entry['readings']:
                if isinstance(item, dict) and type(item.get('reset')) is int and item['reset'] <= now:
                    return False
        return True
    return age < QUOTA_FAILURE_TTL


def _epoch(value):
    """Read Unix seconds, or an ISO timestamp returned by provider APIs."""
    if type(value) in (int, float) and value > 0:
        return int(value / 1000) if value > 10 ** 12 else int(value)
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    if value.endswith('Z'):
        value = value[:-1] + '+00:00'
    value = re.sub(r'(\.\d{6})\d+', r'\1', value)
    try:
        parsed = dt.datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return int(parsed.timestamp())


def _minutes_window(minutes):
    if minutes == 300:
        return '会话'
    if minutes == 10080:
        return '每周'
    if minutes == 43200:
        return '每月'
    if isinstance(minutes, (int, float)) and minutes > 0:
        return f'{round(minutes / 60)} 小时'
    return None


def _codex_credentials(home):
    try:
        path = home / '.codex/auth.json'
        if not stat.S_ISREG(path.lstat().st_mode):
            return None
        obj = json.loads(path.read_text(encoding='utf-8'))
        tokens = obj.get('tokens') if isinstance(obj, dict) else None
        if not isinstance(tokens, dict):
            return None
        token = tokens.get('access_token')
        if isinstance(token, str) and token:
            account = tokens.get('account_id')
            return token, account if isinstance(account, str) else None
    except (OSError, ValueError, TypeError):
        pass
    return None


def _codex_api_readings(home, zone, now):
    credentials = _codex_credentials(home)
    if not credentials:
        return 'no_creds', []
    token, account = credentials
    headers = {'Authorization': 'Bearer ' + token, 'Accept': 'application/json',
               'User-Agent': 'TokenBar'}
    if account:
        headers['ChatGPT-Account-Id'] = account
    obj = _http_json('https://chatgpt.com/backend-api/wham/usage', headers=headers)
    limits = obj.get('rate_limit') if isinstance(obj, dict) else None
    if not isinstance(limits, dict):
        return 'error', []
    result = []
    for field, window in (('primary_window', '会话'), ('secondary_window', '每周')):
        item = limits.get(field)
        if not isinstance(item, dict):
            continue
        used = item.get('used_percent')
        if type(used) not in (int, float):
            continue
        reset = item.get('reset_at')
        if type(reset) in (int, float) and reset <= now:
            continue
        reset_int = int(reset) if type(reset) in (int, float) else None
        record = _reading('Codex', window, used, now, zone, now, reset=reset_int)
        if record:
            result.append(record)
    return 'ok', result


def _scan_codex_lines(lines, fallback_ts):
    latest = (0, None)
    for line in lines:
        if 'rate_limits' not in line or 'used_percent' not in line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        payload = obj.get('payload') if isinstance(obj, dict) else None
        limits = payload.get('rate_limits') if isinstance(payload, dict) else None
        if not isinstance(limits, dict) or not isinstance(limits.get('primary'), dict):
            continue
        ts = _epoch(obj.get('timestamp')) or fallback_ts
        if ts > latest[0]:
            latest = (ts, limits)
    return latest


def _codex_log_readings(home, zone, now):
    """Read the rate limit snapshot Codex writes into its own session rollouts."""
    roots = [home / '.codex/sessions', home / '.codex/archived_sessions']
    cutoff = now - 15 * 86400
    candidates = []
    for root in roots:
        try:
            for base, _, names in os.walk(root):
                for name in names:
                    if not name.endswith('.jsonl'):
                        continue
                    path = os.path.join(base, name)
                    try:
                        info = os.lstat(path)
                        if not stat.S_ISREG(info.st_mode):
                            continue
                        if not 0 < info.st_size <= 64 * 1024 * 1024:
                            continue
                        if info.st_mtime < cutoff:
                            continue
                    except OSError:
                        continue
                    candidates.append((info.st_mtime, info.st_size, path))
        except OSError:
            continue
    candidates.sort(key=lambda item: item[0], reverse=True)
    latest = (0, None)
    best_mtime = 0
    for mtime, size, path in candidates[:CODEX_LOG_MAX_FILES]:
        if latest[1] is not None and mtime < best_mtime - 300 and mtime < latest[0] - 300:
            break
        found = (0, None)
        try:
            if size > CODEX_LOG_TAIL_BYTES:
                with open(path, 'rb') as stream:
                    stream.seek(size - CODEX_LOG_TAIL_BYTES)
                    stream.readline()
                    found = _scan_codex_lines((raw.decode('utf-8', 'ignore') for raw in stream), int(mtime))
            if found[1] is None:
                with open(path, 'r', encoding='utf-8', errors='ignore') as stream:
                    found = _scan_codex_lines(stream, int(mtime))
        except OSError:
            continue
        if found[1] is not None and found[0] > latest[0]:
            latest = found
            best_mtime = mtime
    if latest[1] is None:
        return []
    result = []
    for field in ('primary', 'secondary'):
        item = latest[1].get(field)
        if not isinstance(item, dict) or type(item.get('used_percent')) not in (int, float):
            continue
        window = _minutes_window(item.get('window_minutes'))
        if not window:
            continue
        reset = item.get('resets_at')
        if type(reset) in (int, float) and reset <= now:
            continue
        reset_int = int(reset) if type(reset) in (int, float) else None
        record = _reading('Codex', window, item['used_percent'], latest[0], zone, now, reset=reset_int)
        if record:
            result.append(record)
    return result


def _can_use_mac_keychain(home):
    if sys.platform != 'darwin':
        return False
    try:
        import pwd
        return Path(home).resolve() == Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()
    except (ImportError, KeyError, OSError):
        return False


def _claude_token(home, allow_keychain=True):
    paths = []
    config_dir = os.environ.get('CLAUDE_CONFIG_DIR')
    if config_dir:
        paths.append(Path(config_dir) / '.credentials.json')
    paths.append(home / '.claude/.credentials.json')
    for path in paths:
        try:
            if not stat.S_ISREG(path.lstat().st_mode):
                continue
            obj = json.loads(path.read_text(encoding='utf-8'))
            oauth = obj.get('claudeAiOauth') if isinstance(obj, dict) else None
            if not isinstance(oauth, dict):
                continue
            token = oauth.get('accessToken') or oauth.get('access_token')
            if isinstance(token, str) and token:
                return token, None
        except (OSError, ValueError, TypeError):
            continue
    if allow_keychain and _can_use_mac_keychain(home):
        try:
            command = ['/usr/bin/security', 'find-generic-password', '-s', 'Claude Code-credentials']
            account = os.environ.get('USER') or os.environ.get('USERNAME')
            if account:
                command.extend(['-a', account])
            command.append('-w')
            result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=1.5)
            if result.returncode == 0 and result.stdout.strip():
                obj = json.loads(result.stdout)
                oauth = obj.get('claudeAiOauth') if isinstance(obj, dict) else None
                if isinstance(oauth, dict):
                    token = oauth.get('accessToken') or oauth.get('access_token')
                    if isinstance(token, str) and token:
                        return token, None
            elif result.returncode in (36, 51, 128):
                return None, 'keychain_blocked'
        except subprocess.TimeoutExpired:
            return None, 'keychain_blocked'
        except (OSError, ValueError, TypeError):
            pass
    return None, 'no_creds'


def _claude_api_readings(home, zone, now, allow_keychain=True):
    token, reason = _claude_token(home, allow_keychain=allow_keychain)
    if not token:
        return reason or 'no_creds', []
    obj = _http_json('https://api.anthropic.com/api/oauth/usage', headers={
        'Authorization': 'Bearer ' + token, 'anthropic-beta': 'oauth-2025-04-20',
        'Accept': 'application/json', 'User-Agent': 'TokenBar',
    })
    if not isinstance(obj, dict):
        return 'error', []
    result = []
    for field, window in (('five_hour', '会话'), ('seven_day', '每周'),
                          ('seven_day_sonnet', 'Sonnet 每周'), ('seven_day_opus', 'Opus 每周')):
        item = obj.get(field)
        if not isinstance(item, dict):
            continue
        used = item.get('utilization')
        if type(used) not in (int, float):
            continue
        reset = _epoch(item.get('resets_at'))
        if reset is not None and reset <= now:
            continue
        record = _reading('Claude Code', window, used, now, zone, now, reset=reset)
        if record:
            result.append(record)
    return 'ok', result


def _orca_readings(home, zone, now):
    """Optional Orca cache. Never required: use it only as an extra local source."""
    if sys.platform == 'darwin':
        base = home/'Library/Application Support'
    elif sys.platform == 'win32':
        base = Path(os.environ.get('APPDATA', home/'AppData/Roaming'))
    else:
        base = home/'.config'
    path = base/'orca/orca-usage-readings.json'
    limit = 2 * 1024 * 1024
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            return []
        with path.open('rb') as stream:
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            return []
        obj = json.loads(raw)
    except (OSError, ValueError, RecursionError):
        return []
    if not isinstance(obj, dict) or obj.get('version') != 1 or not isinstance(obj.get('series'), dict):
        return []
    result = []
    for key, series in obj['series'].items():
        parts = key.split('|')
        if len(parts) != 4 or parts[0] != 'local' or parts[2] != 'default':
            continue
        provider, window = PROVIDERS.get(parts[1]), WINDOWS.get(parts[3])
        if not provider or not window or not isinstance(series, dict) or not isinstance(series.get('points'), list):
            continue
        latest = None
        for point in series['points']:
            if not isinstance(point, list) or len(point) != 3:
                continue
            ts, pct, reset = point
            if type(ts) is not int or not now - 14 * 86400 <= ts <= now + 300:
                continue
            if type(pct) not in (int, float) or not 0 <= pct <= 100:
                continue
            if reset is not None and (type(reset) is not int or not ts < reset < 4102444800):
                continue
            if not latest or ts >= latest[0]:
                latest = point
        if latest:
            ts, pct, reset = latest
            if reset and reset <= now:
                continue
            record = _reading(provider, window, pct, ts, zone, now)
            if record:
                result.append(record)
    return result


def quota_snapshot(home, zone, now=None, active=None, cache_path=None):
    """Return account quota readings without requiring Orca.

    When active is provided (provider display names), only those providers are
    queried and returned. The optional Orca readings cache is merely a fallback.
    """
    now = int(time.time()) if now is None else now
    wanted = None if active is None else set(active)
    cache = _load_quota_cache(cache_path)
    cache_dirty = False
    records = []
    codex_api_records = []
    to_fetch = []

    for name in ('Codex', 'Claude Code'):
        if wanted is not None and name not in wanted:
            continue
        entry = cache.get(name)
        if _cache_is_fresh(entry, now):
            cached = _hydrate_cached(name, entry, zone, now)
            records.extend(cached)
            if name == 'Codex':
                codex_api_records.extend(cached)
            continue
        allow_keychain = True
        if name == 'Claude Code' and isinstance(entry, dict):
            blocked_until = entry.get('keychain_blocked_until')
            if type(blocked_until) is int and now < blocked_until <= now + QUOTA_KEYCHAIN_BACKOFF:
                allow_keychain = False
        to_fetch.append((name, allow_keychain))

    def _run_fetch(item):
        name, allow_keychain = item
        try:
            if name == 'Codex':
                status, fetched = _codex_api_readings(home, zone, now)
            else:
                status, fetched = _claude_api_readings(home, zone, now, allow_keychain=allow_keychain)
            return name, status, fetched
        except Exception:
            return name, 'error', []

    if len(to_fetch) == 1:
        outcomes = [_run_fetch(to_fetch[0])]
    elif len(to_fetch) > 1:
        with ThreadPoolExecutor(max_workers=len(to_fetch)) as pool:
            outcomes = list(pool.map(_run_fetch, to_fetch))
    else:
        outcomes = []

    for name, status, fetched in outcomes:
        entry = cache.get(name)
        prior_dict = entry if isinstance(entry, dict) else {}
        prior_readings = prior_dict.get('readings') if isinstance(prior_dict.get('readings'), list) else []
        blocked_until = prior_dict.get('keychain_blocked_until')
        keep_blocked = (type(blocked_until) is int and now < blocked_until <= now + QUOTA_KEYCHAIN_BACKOFF)
        if status == 'ok':
            records.extend(fetched)
            if name == 'Codex':
                codex_api_records.extend(fetched)
            cache[name] = {'checked_at': now, 'ok': True, 'readings': _serialize_readings(fetched)}
            cache_dirty = True
        elif status == 'error':
            kept = _hydrate_cached(name, prior_dict, zone, now)
            records.extend(kept)
            if name == 'Codex':
                codex_api_records.extend(kept)
            updated = {'checked_at': now, 'ok': False, 'readings': prior_readings}
            if keep_blocked:
                updated['keychain_blocked_until'] = blocked_until
            cache[name] = updated
            cache_dirty = True
        elif status == 'keychain_blocked':
            kept = _hydrate_cached(name, prior_dict, zone, now)
            records.extend(kept)
            cache[name] = {
                'checked_at': now,
                'ok': False,
                'readings': prior_readings,
                'keychain_blocked_until': now + QUOTA_KEYCHAIN_BACKOFF,
            }
            cache_dirty = True
        else:  # no_creds
            if prior_readings:
                updated = {'readings': []}
                if keep_blocked:
                    updated['keychain_blocked_until'] = blocked_until
                cache[name] = updated
                cache_dirty = True

    if cache_dirty:
        _save_quota_cache(cache_path, cache)

    if (wanted is None or 'Codex' in wanted) and not codex_api_records:
        try:
            records.extend(_codex_log_readings(home, zone, now))
        except Exception:
            pass

    for record in _orca_readings(home, zone, now):
        if wanted is None or record['name'] in wanted:
            records.append(record)
    best = {}
    for record in records:
        key = (record['name'], record['window'])
        current = best.get(key)
        if current is None or record['_ts'] > current['_ts']:
            best[key] = record
    result = []
    for record in best.values():
        item = dict(record)
        item.pop('_ts', None)
        item.pop('_reset', None)
        result.append(item)
    return sorted(result, key=lambda item: (item['stale'], item['name'], item['window']))


def quota_gaps(quotas, active=None):
    seen = {q['name'] for q in quotas}
    if active is None:
        names = ['MiniMax', 'Cursor', 'GitHub Copilot', 'Mistral Vibe', 'GLM Coding Plan']
    else:
        names = [name for name in QUOTA_APPS if name in active and name != 'DeepSeek API']
    gaps = [dict(name=name, status=GAP_STATUSES.get(name, '暂无可用的账户额度'))
            for name in names if name not in seen]
    if active is None or 'DeepSeek API' in active:
        gaps.append(dict(name='DeepSeek API', status='预付余额查询尚未接入'))
    return gaps
