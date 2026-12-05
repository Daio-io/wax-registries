"""Generate the Compose Material 3 registry from a pinned AndroidX module archive."""

import argparse
import json
import re
from pathlib import Path

MODULE = Path("compose/material3/material3")
MATERIAL3_PACKAGE = "androidx.compose.material3"
SOURCE_SETS = ("commonMain", "androidMain", "jvmAndAndroidMain")
THEME_ROLES = {
    "ColorScheme": ("colorScheme", "color", "Color"),
    "Shapes": ("shapes", "radius", "CornerBasedShape"),
    "Typography": ("typography", "typography", "TextStyle"),
}


def evidence(path, line):
    return {
        "status": "partial",
        "source_evidence": {"path": (MODULE / path).as_posix(), "start_line": line},
    }


def kebab_case(symbol):
    return re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", symbol).lower()


def source_details(source_files, package, facade, symbol):
    filename = facade.removesuffix("Kt").replace("_", ".") + ".kt"
    pattern = re.compile(r"\bfun\s+(?:<[^>]+>\s*)?(?:[\w.]+\.)?" + symbol + r"\(")
    for source_set in SOURCE_SETS:
        path = Path("src") / source_set / "kotlin" / package.replace(".", "/") / filename
        if path not in source_files:
            continue
        for line, source in enumerate(source_files[path], 1):
            if pattern.search(source) and re.match(r"^(?:public |actual |expect |inline |fun )", source):
                return evidence(path, line)
    return None


def discovered_details(component):
    details = component.get("details", {})
    source = details.get("source_evidence")
    if not source or "signature" not in details:
        return None

    signature = details["signature"]
    for parameter in signature.get("parameters", []):
        parameter.pop("description", None)
    return {
        "status": "partial",
        "source_evidence": {**source, "path": (MODULE / source["path"]).as_posix()},
        "signature": signature,
    }


def public_components(api_lines, source_files, discovery):
    discovered = {
        (component.get("package"), component["symbol"]): discovered_details(component)
        for component in discovery["components"]
    }
    components = {}
    package = facade = None
    for line, declaration in enumerate(api_lines, 1):
        if match := re.fullmatch(r"package ([\w.]+) \{", declaration):
            package = match[1]
        elif match := re.match(r"  .*\bclass (\w+Kt) \{", declaration):
            facade = match[1]
        elif declaration == "  }":
            facade = None
        elif (
            facade
            and declaration.startswith("    method ")
            and "@androidx.compose.runtime.Composable " in declaration
            and "@BytecodeOnly " not in declaration
            and " public static " in declaration
        ):
            signature = declaration.partition(" public static ")[2]
            match = re.search(r" ([A-Z]\w+)\(", signature)
            if not match:
                continue
            symbol = match[1]
            if symbol.startswith("Provide") or symbol.endswith("Effect"):
                continue
            key = (package, symbol)
            # One registry record covers all callable overloads of the symbol.
            if key not in components:
                components[key] = {
                    "id": f"ds.{kebab_case(symbol)}",
                    "package": package,
                    "symbol": symbol,
                    "details": discovered.get(key)
                    or source_details(source_files, package, facade, symbol)
                    or evidence(Path("api/current.txt"), line),
                }

    return sorted(components.values(), key=lambda entry: entry["id"])


def public_theme_tokens(api_lines, source_files):
    tokens = []
    theme_class = None
    for declaration in api_lines:
        if match := re.match(r"  .*\bclass (ColorScheme|Shapes|Typography) \{", declaration):
            theme_class = match[1]
        elif declaration == "  }":
            theme_class = None
        elif theme_class and declaration.startswith("    property "):
            role, category, kotlin_type = THEME_ROLES[theme_class]
            match = re.search(rf"\.{kotlin_type} (\w+);$", declaration)
            if not match:
                continue
            name = match[1]
            path = Path("src/commonMain/kotlin/androidx/compose/material3") / f"{theme_class}.kt"
            pattern = re.compile(rf"\s*public val {name}: {kotlin_type}\b")
            line = next(i for i, source in enumerate(source_files[path], 1) if pattern.match(source))
            tokens.append(
                {
                    "id": f"token.material-theme.{kebab_case(role)}.{kebab_case(name)}",
                    "key": f"MaterialTheme.{role}.{name}",
                    "package": MATERIAL3_PACKAGE,
                    "category": category,
                    "details": evidence(path, line),
                }
            )
    return sorted(tokens, key=lambda entry: entry["id"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("module_archive", type=Path, help="unpacked material3 module archive")
    parser.add_argument("discovery", type=Path, help="Wax Compose discovery JSON")
    args = parser.parse_args()

    api_lines = (args.module_archive / "api/current.txt").read_text(encoding="utf-8").splitlines()
    source_files = {}
    for source_set in SOURCE_SETS:
        root = args.module_archive / "src" / source_set
        for path in root.rglob("*.kt"):
            source_files[path.relative_to(args.module_archive)] = path.read_text(
                encoding="utf-8"
            ).splitlines()

    discovery = json.loads(args.discovery.read_bytes())
    registry = {
        "components": public_components(api_lines, source_files, discovery),
        "schema_version": 1,
        "tokens": public_theme_tokens(api_lines, source_files),
    }
    if not registry["components"] or not registry["tokens"]:
        raise SystemExit("No public Compose components or MaterialTheme roles found")
    print(json.dumps(registry, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
