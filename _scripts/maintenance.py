"""Repository maintenance: finds (and optionally fixes) recurring formatting errors.

Usage (from the repository root or anywhere inside it):
    python _scripts/maintenance.py          # report only; exit code 1 if anything is found
    python _scripts/maintenance.py --fix    # apply the safe automatic fixes, then report the rest

Automatic fixes (--fix):
    - List items written as "-   item" (dash + 3 spaces) become "- item"; same for "1.  item".
    - Trailing spaces/tabs at the end of non-empty lines are removed.
    - Entries whose translation is identical to the term keep only the term: "- `Rosa` Rosa" → "- `Rosa`".
    - assets/js/languages.js: pages missing from a language's menu are added (in alphabetical
      position), links to files that no longer exist are removed and duplicate links are dropped.

Reported only (need a human decision):
    - Unbalanced <ruby>, <code>, <font>, <a>, <b>, <i> tags on a line, and unbalanced <span> per file.
    - Odd number of backticks on a line (often a "´" typed instead of a backtick).
    - Malformed nested bullets ("- - item") and indentation that is not a multiple of 4 spaces.
    - Empty code spans in entries ("- `` text").
    - The same entry listed twice in the same section of a file.
    - Language folders that are not in assets/js/languages.js at all.

Line endings (LF/CRLF) of each file are preserved.
"""

import collections
import os
import re
import subprocess
import sys
import unicodedata

if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')

ROOT = subprocess.run(['git', 'rev-parse', '--show-toplevel'], capture_output=True, text=True,
                      cwd=os.path.dirname(os.path.abspath(__file__))).stdout.strip()
os.chdir(ROOT)

NAV_FILE = 'assets/js/languages.js'
SKIP_PREFIXES = ('_site/', 'reports/', '_scripts/', 'node_modules/')
# Folders whose menus are curated by hand (not one page per file).
NAV_MANUAL = {'Alfabetos', 'Música', 'Linguística'}
TENGWAR_SPAN = re.compile(r"<span style=\"font-family: '[^']*'[^>]*>.*?</span>")
TENGWAR_TD = re.compile(r"<td style=\"font-family: '[^']*'[^>]*>.*?</td>")
LINE_TAGS = ('ruby', 'code', 'font', 'a', 'b', 'i')
# Pages that list example letters/forms on purpose: no duplicate-entry check there.
NO_DUP_CHECK = ('regras', 'fonética', 'conjugações', 'dialetos', 'partículas', 'keigo', 'kanji', 'radicais')
# "- `Rosa` Rosa" (translation identical to the term): only the term is kept, "- `Rosa`".
SAME_TRANSLATION = re.compile(r'^(\s*- `([^`]+)`) ([^/`]+?)(\s*[🚹🚺✴️]*)$')


def tracked_markdown():
    out = subprocess.run(['git', '-c', 'core.quotepath=off', 'ls-files', '--cached', '--others',
                          '--exclude-standard', '*.md'], capture_output=True, text=True, encoding='utf-8').stdout
    return sorted(f for f in out.splitlines() if f and not f.startswith(SKIP_PREFIXES) and os.path.exists(f))


def read(path):
    raw = open(path, encoding='utf-8', newline='').read()
    return raw.replace('\r\n', '\n'), '\r\n' in raw


def write(path, text, crlf):
    if crlf:
        text = text.replace('\n', '\r\n')
    open(path, 'w', encoding='utf-8', newline='').write(text)


# ---------------------------------------------------------------- automatic fixes

def fix_markdown(text):
    """Returns the fixed text and how many lines changed."""
    lines = text.split('\n')
    out = []
    for line in lines:
        new = re.sub(r'^((?:>\s*)?[ \t]*)-   (?=\S)', r'\1- ', line)
        new = re.sub(r'^([ \t]*\d+\.)  (?=\S)', r'\1 ', new)
        same = SAME_TRANSLATION.match(new)
        if same and same.group(2).strip().lower() == same.group(3).strip().lower():
            new = same.group(1) + same.group(4)
        if new.strip():
            new = new.rstrip(' \t')
        out.append(new)
    changed = sum(1 for a, b in zip(lines, out) if a != b)
    return '\n'.join(out), changed


def sort_key(name):
    return ''.join(c for c in unicodedata.normalize('NFD', name.lower()) if not unicodedata.combining(c))


def display_name(page):
    return {'regras': '◆ Regras', 'fonética': '◆ Fonética e Fonologia'}.get(page, page[0].upper() + page[1:])


def sync_nav(apply, report):
    text, crlf = read(NAV_FILE)
    listed_folders = set()

    def fix_block(match):
        head, folder, body, tail = match.group(1), match.group(2), match.group(3), match.group(4)
        listed_folders.add(folder)
        if folder in NAV_MANUAL or not os.path.isdir(folder):
            return match.group(0)
        files = {f[:-3] for f in os.listdir(folder) if f.endswith('.md')}
        items = re.findall(r"\{ page: '([^']+)', displayName: '([^']+)' \}", body)
        seen, out = set(), []
        for page, name in items:
            if not page.startswith('..') and page not in files:
                report(f"{NAV_FILE}: menu of '{folder}' links to missing page '{page}'", fixable=True)
                continue
            if page in seen:
                report(f"{NAV_FILE}: menu of '{folder}' lists '{page}' twice", fixable=True)
                continue
            seen.add(page)
            out.append([page, name])
        for page in sorted(files - seen, key=sort_key):
            report(f"{NAV_FILE}: page '{folder}/{page}.md' is not in the menu", fixable=True)
            entry = [page, display_name(page)]
            if page == 'regras':
                out.insert(0, entry)
            elif page == 'fonética':
                pos = max([i + 1 for i, (_, n) in enumerate(out) if n.startswith('◆')] or [0])
                out.insert(pos, entry)
            else:
                pos = next((i for i, (p, n) in enumerate(out)
                            if not n.startswith('◆') and not p.startswith('..') and sort_key(p) > sort_key(page)), len(out))
                out.insert(pos, entry)
        indent = re.search(r'\n(\s*)\{ page', body)
        indent = indent.group(1) if indent else '\t\t'
        new_body = '\n' + ''.join(f"{indent}{{ page: '{p}', displayName: '{n}' }},\n" for p, n in out) + indent[:-1]
        return head + (new_body if out != [list(i) for i in items] else body) + tail

    new = re.sub(r"(folder: '([^']+)',\s*displayName: '[^']+',\s*subpages: \[)(.*?)(\])", fix_block, text, flags=re.S)
    if apply and new != text:
        write(NAV_FILE, new, crlf)

    # Language folders with pages but no menu at all.
    folders = {os.path.dirname(f) for f in tracked_markdown() if '/' in f}
    for folder in sorted(folders):
        top = folder.split('/')[0]
        if folder in listed_folders or top in NAV_MANUAL or top in listed_folders and folder == top:
            continue
        if any(lf.startswith(folder + '/') for lf in listed_folders):
            continue  # parent of listed folders (e.g. Eldarin)
        if top in NAV_MANUAL or folder.startswith(tuple(m + '/' for m in NAV_MANUAL)):
            continue
        report(f"{NAV_FILE}: folder '{folder}' has pages but no menu entry")


# ---------------------------------------------------------------- checks (report only)

def check_markdown(path, text, report):
    sections = collections.defaultdict(collections.Counter)
    section = ''
    page = os.path.splitext(os.path.basename(path))[0]
    check_dups = not page.startswith(NO_DUP_CHECK)
    span_open = span_close = 0
    for n, line in enumerate(text.split('\n'), 1):
        where = f'{path}:{n}'
        if line.startswith('#'):
            section = line
        span_open += len(re.findall(r'<span[ >]', line))
        span_close += line.count('</span>')
        clean = TENGWAR_TD.sub('', TENGWAR_SPAN.sub('', line))
        for tag in LINE_TAGS:
            opened = len(re.findall(f'<{tag}[ >]', clean))
            closed = clean.count(f'</{tag}>')
            if opened != closed:
                report(f'{where}: unbalanced <{tag}> ({opened} opened, {closed} closed): {line.strip()[:80]}')
        if clean.count('`') % 2 and '<code>' not in clean:
            hint = " (is a '´' standing in for a backtick?)" if '´' in clean else ''
            report(f'{where}: odd number of backticks{hint}: {line.strip()[:80]}')
        if re.match(r'^\s*-\s+-\s', line):
            report(f"{where}: malformed nested bullet ('- - '): {line.strip()[:80]}")
        indent = re.match(r'^( +)[-*] ', line)
        if indent and len(indent.group(1)) % 4:
            report(f'{where}: list indented with {len(indent.group(1))} spaces (expected a multiple of 4)')
        if re.match(r'^\s*- ``', line):
            report(f'{where}: empty code span in entry: {line.strip()[:80]}')
        # Top-level entries only; readings (<rt>) are kept so homographs with different readings differ.
        entry = re.match(r'^- (?:<font[^>]*>)?(?:<code>(.*?)</code>|`([^`]+)`)', line)
        if entry and check_dups:
            key = re.sub(r'<(?!/?rt>)[^>]+>', '', entry.group(1) or entry.group(2)).strip().lower()
            sections[section][key] += 1
            if sections[section][key] == 2:
                word = re.sub(r'<rt>(.*?)</rt>', r'(\1)', key)
                report(f"{where}: '{word}' is listed more than once in section '{re.sub(r'<rt>.*?</rt>|<[^>]+>', '', section).strip('# ')[:40]}'")
    if span_open != span_close:
        report(f'{path}: unbalanced <span> in file ({span_open} opened, {span_close} closed)')


# ---------------------------------------------------------------- main

def main():
    apply = '--fix' in sys.argv
    found = collections.Counter()
    messages = []

    def report(msg, fixable=False):
        found['fixed' if fixable and apply else 'fixable' if fixable else 'manual'] += 1
        messages.append(('FIXED ' if fixable and apply else 'FIX   ' if fixable else 'CHECK ') + msg)

    for path in tracked_markdown():
        text, crlf = read(path)
        fixed, changed = fix_markdown(text)
        if changed:
            report(f'{path}: {changed} line(s) with list spacing, trailing whitespace or a repeated translation', fixable=True)
            if apply:
                write(path, fixed, crlf)
                text = fixed
        check_markdown(path, text, report)

    sync_nav(apply, report)

    for m in messages:
        print(m)
    print()
    if apply:
        print(f"{found['fixed']} problem(s) fixed automatically, {found['manual']} need manual review.")
    else:
        print(f"{found['fixable']} problem(s) can be fixed with --fix, {found['manual']} need manual review.")
    return 1 if found['fixable'] or found['manual'] else 0


if __name__ == '__main__':
    sys.exit(main())
