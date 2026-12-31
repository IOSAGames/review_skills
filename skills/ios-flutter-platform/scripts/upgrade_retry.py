"""Recognize the retired EVC retry UI without replacing customized downloads."""
import hashlib
import re
from pathlib import Path


# Exact retired standalone Swift alert, normalized for the project name.
PROMPT_DIGEST = '648ed06e8ad0fe5ad265a88fc32468cb63b342849e1f57195a4d19a5c7540e6b'


def prompt_template_digest(layout, text):
    """Normalize generated identifiers only, leaving application edits intact."""
    if not layout.legacy:
        names = {layout.symbol(base): base for base in layout.symbols}
        names[layout.title + 'DownloadPrompt'] = 'DownloadRetryPrompt'
        text = re.sub(r'\b\w+\b', lambda m: names.get(m[0], m[0]), text)
    return hashlib.sha256(text.encode()).hexdigest()


def without_prompt_reference(text, file):
    """Only remove the four exact PBX entries the generator wrote."""
    name = Path(file).name
    if name not in text:
        return text
    label = name + ' in Sources'
    def uid(kind, title):
        return hashlib.sha256(f'ios-platform:{kind}:{title}'.encode()).hexdigest()[:24].upper()

    ref = uid('PBXFileReference', name)
    build = uid('PBXBuildFile', label)
    expected = [
        f'{build} /* {label} */ = {{isa = PBXBuildFile; fileRef = {ref} /* {name} */; }};',
        f'{ref} /* {name} */ = {{isa = PBXFileReference; lastKnownFileType = sourcecode.swift; path = {name}; sourceTree = "<group>"; }};',
        f'{ref} /* {name} */,',
        f'{build} /* {label} */,',
    ]
    lines = text.splitlines(keepends=True)
    related = [line.strip() for line in lines if name in line or ref in line or build in line]
    if sorted(related) != sorted(expected):
        return None
    return ''.join(line for line in lines if line.strip() not in expected)
