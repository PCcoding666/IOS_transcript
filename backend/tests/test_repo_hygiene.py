import plistlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

SECRET_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9]{8,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"LTAI[A-Za-z0-9]{8,}"),
)


def test_example_env_has_placeholders_only():
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "DASHSCOPE_API_KEY=your-dashscope-api-key" in example
    assert "YOUR_WORKSPACE_ID" in example
    assert "your-access-key-id" in example
    for pattern in SECRET_PATTERNS:
        assert pattern.search(example) is None
    gitignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert ".env" in gitignore


def test_ios_project_has_no_team_and_wires_the_share_extension():
    project = (ROOT / "ios/VoiceMemoTranscript.xcodeproj/project.pbxproj").read_text(encoding="utf-8")
    assert "DEVELOPMENT_TEAM" not in project
    assert "com.pccoding666.voicememotranscript" in project
    assert "com.apple.product-type.app-extension" in project
    assert "Embed Foundation Extensions" in project
    assert "CODE_SIGNING_REQUIRED = NO" in project

    app_entitlements = plistlib.loads(
        (ROOT / "ios/VoiceMemoTranscript/VoiceMemoTranscript.entitlements").read_bytes()
    )
    ext_entitlements = plistlib.loads(
        (ROOT / "ios/ShareExtension/ShareExtension.entitlements").read_bytes()
    )
    group = ["group.com.pccoding666.voicememotranscript"]
    assert app_entitlements["com.apple.security.application-groups"] == group
    assert ext_entitlements["com.apple.security.application-groups"] == group
    assert group[0] in (ROOT / "ios/Shared/AppGroup.swift").read_text(encoding="utf-8")

    extension_plist = plistlib.loads((ROOT / "ios/ShareExtension/Info.plist").read_bytes())
    extension_info = extension_plist["NSExtension"]
    assert extension_info["NSExtensionPointIdentifier"] == "com.apple.share-services"
    rule = extension_info["NSExtensionAttributes"]["NSExtensionActivationRule"]
    assert "public.audio" in rule
    assert "ShareViewController" in extension_info["NSExtensionPrincipalClass"]


def test_sources_do_not_embed_secrets_or_private_recording_paths():
    roots = [ROOT / "backend" / "app", ROOT / "ios", ROOT / ".github", ROOT / "README.md", ROOT / ".env.example"]
    text_suffixes = {".py", ".swift", ".plist", ".entitlements", ".xcprivacy", ".md", ".yml", ".example", ".txt"}
    for root in roots:
        paths = [root] if root.is_file() else [path for path in root.rglob("*") if path.is_file()]
        for path in paths:
            if path.suffix not in text_suffixes and path.name not in {".env.example", "project.pbxproj"}:
                continue
            if "gen_xcodeproj.py" == path.name:
                continue
            text = path.read_text(encoding="utf-8")
            if path.suffix in {".py", ".swift", ".plist", ".entitlements"}:
                assert "/private/var/mobile" not in text
            for pattern in SECRET_PATTERNS:
                assert pattern.search(text) is None, path
    ios_text = "\n".join(path.read_text(encoding="utf-8") for path in (ROOT / "ios").rglob("*.swift"))
    assert "qwen-audio-3.1-asr-flash-message" not in ios_text
    assert "DASHSCOPE_API_KEY" in ios_text  # the settings screen tells the user the key stays on the server
