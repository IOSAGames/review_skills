"""Check the Runner.app resources after Flutter has embedded its frameworks."""

import argparse
import sys
from pathlib import Path


def check_privacy_html(bundle, relative):
    path = bundle / relative
    if (relative.anchor or '..' in relative.parts or relative.suffix.lower() not in {'.html', '.htm'}
            or path.resolve() != path or not path.is_file() or not path.read_bytes().strip()):
        sys.exit(f"error: missing, empty or invalid bundled privacy HTML: {relative}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('--privacy-html', type=Path, action='append', default=[],
                        help='Bundle-relative privacy policy HTML, repeat for localizations')
    args = parser.parse_args()
    bundle = args.bundle.resolve()
    if not bundle.is_dir():
        sys.exit(f"error: Runner app bundle is missing: {bundle}")
    for relative in args.privacy_html:
        check_privacy_html(bundle, relative)

    # Xcode can flatten individual resource files into the app root. Compare
    # them with the actual module sources so unrelated resources remain valid.
    project = Path(__file__).resolve().parents[2]
    modules = {"platform_app", "platform_hot"}
    sources = {}
    for module in modules:
        for source in (project / module).rglob("*.dart"):
            sources.setdefault(source.name, []).append(source)

    for resource in bundle.rglob("*"):
        if resource.name == ".evc-signing" or resource.suffix.lower() == ".seed":
            sys.exit(f"error: Runner contains signing material: {resource}")
        if resource.suffix in {".evc", ".qjs"} or (
            resource.name in modules | {"platform"} and resource.parent.name in {bundle.name, "flutter_assets"}
        ):
            sys.exit(f"error: Runner contains a platform module resource: {resource}")
        if resource.name in sources and resource.is_file():
            content = resource.read_bytes()
            if any(source.read_bytes() == content for source in sources[resource.name]):
                sys.exit(f"error: Runner contains a platform module source: {resource}")


if __name__ == "__main__":
    main()
