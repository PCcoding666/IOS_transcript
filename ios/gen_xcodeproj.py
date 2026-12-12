#!/usr/bin/env python3
"""Generate the Xcode project for VoiceMemoTranscript. Run from anywhere."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT / "VoiceMemoTranscript.xcodeproj"


def oid(name: str) -> str:
    return hashlib.sha1(name.encode("utf-8")).hexdigest()[:24].upper()


def scalar(value: object) -> str:
    text = str(value)
    if re.fullmatch(r"[A-Za-z0-9_./+]+", text):
        return text
    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def settings_block(items: list[tuple[str, object]], indent: str = "\t\t\t") -> str:
    lines = ["{"]
    for key, value in items:
        if isinstance(value, list):
            inner = "\n".join(f"{indent}\t{scalar(item)}," for item in value)
            lines.append(f"{indent}{key} = (\n{inner}\n{indent});")
        else:
            lines.append(f"{indent}{key} = {scalar(value)};")
    lines.append("\t\t\t};" if indent == "\t\t\t" else indent[:-1] + "};")
    return "\n".join(lines)


def main() -> None:
    app_sources = [
        "VoiceMemoTranscriptApp.swift",
        "LibraryView.swift",
        "MemoDetailView.swift",
        "SettingsView.swift",
        "MemoStore.swift",
        "Models.swift",
        "AppSettings.swift",
        "TranscriptionClient.swift",
        "UploadRetry.swift",
        "BackgroundUploadCenter.swift",
        "MarkdownDocument.swift",
        "MarkdownSummary.swift",
    ]
    shared_sources = ["AppGroup.swift", "SharedInbox.swift"]
    ext_sources = ["ShareViewController.swift"]

    ids: dict[str, str] = {}

    def ident(key: str) -> str:
        ids[key] = oid(key)
        return ids[key]

    project_id = ident("project")
    main_group = ident("group:main")
    products_group = ident("group:products")
    app_group = ident("group:app")
    ext_group = ident("group:ext")
    shared_group = ident("group:shared")
    app_target = ident("target:app")
    ext_target = ident("target:ext")
    app_product = ident("product:app")
    ext_product = ident("product:ext")
    app_sources_phase = ident("phase:app:sources")
    app_frameworks_phase = ident("phase:app:frameworks")
    app_resources_phase = ident("phase:app:resources")
    embed_phase = ident("phase:embed")
    ext_sources_phase = ident("phase:ext:sources")
    ext_frameworks_phase = ident("phase:ext:frameworks")
    ext_resources_phase = ident("phase:ext:resources")
    proxy_id = ident("proxy:ext")
    dependency_id = ident("dep:ext")
    embed_build = ident("build:embed")
    project_list = ident("cfglist:project")
    app_list = ident("cfglist:app")
    ext_list = ident("cfglist:ext")
    for name in ("project:Debug", "project:Release", "app:Debug", "app:Release", "ext:Debug", "ext:Release"):
        ident(f"cfg:{name}")

    file_refs: dict[str, str] = {}

    def file_ref(key: str) -> str:
        file_refs[key] = ident(f"fileref:{key}")
        return file_refs[key]

    for name in app_sources:
        file_ref(f"app:{name}")
    for name in shared_sources:
        file_ref(f"shared:{name}")
    for name in ext_sources:
        file_ref(f"ext:{name}")
    file_ref("app:Assets.xcassets")
    file_ref("app:PrivacyInfo.xcprivacy")
    file_ref("app:Info.plist")
    file_ref("app:entitlements")
    file_ref("ext:PrivacyInfo.xcprivacy")
    file_ref("ext:Info.plist")
    file_ref("ext:entitlements")

    build_files: list[tuple[str, str, str]] = []

    def build_file(key: str, ref: str) -> str:
        build_id = ident(f"build:{key}")
        build_files.append((build_id, ref, key))
        return build_id

    app_source_builds = [build_file(f"app-src:{name}", file_refs[f"app:{name}"]) for name in app_sources]
    app_source_builds += [build_file(f"app-shared:{name}", file_refs[f"shared:{name}"]) for name in shared_sources]
    app_resource_builds = [
        build_file("app-res:assets", file_refs["app:Assets.xcassets"]),
        build_file("app-res:privacy", file_refs["app:PrivacyInfo.xcprivacy"]),
    ]
    ext_source_builds = [build_file(f"ext-src:{name}", file_refs[f"ext:{name}"]) for name in ext_sources]
    ext_source_builds += [build_file(f"ext-shared:{name}", file_refs[f"shared:{name}"]) for name in shared_sources]
    ext_resource_builds = [build_file("ext-res:privacy", file_refs["ext:PrivacyInfo.xcprivacy"])]

    def ref_block(ref_id: str, filetype: str, path: str, source_tree: str = '"<group>"') -> str:
        return (
            f"\t\t{ref_id} /* {path} */ = {{\n"
            f"\t\t\tisa = PBXFileReference;\n"
            f"\t\t\tlastKnownFileType = {scalar(filetype)};\n"
            f"\t\t\tpath = {scalar(path)};\n"
            f"\t\t\tsourceTree = {source_tree};\n"
            f"\t\t}};"
        )

    file_ref_lines = []
    for name in app_sources:
        file_ref_lines.append(ref_block(file_refs[f"app:{name}"], "sourcecode.swift", name))
    for name in shared_sources:
        file_ref_lines.append(ref_block(file_refs[f"shared:{name}"], "sourcecode.swift", name))
    for name in ext_sources:
        file_ref_lines.append(ref_block(file_refs[f"ext:{name}"], "sourcecode.swift", name))
    file_ref_lines.append(ref_block(file_refs["app:Assets.xcassets"], "folder.assetcatalog", "Assets.xcassets"))
    file_ref_lines.append(ref_block(file_refs["app:PrivacyInfo.xcprivacy"], "text.xml", "PrivacyInfo.xcprivacy"))
    file_ref_lines.append(ref_block(file_refs["app:Info.plist"], "text.plist.xml", "Info.plist"))
    file_ref_lines.append(
        ref_block(file_refs["app:entitlements"], "text.plist.entitlements", "VoiceMemoTranscript.entitlements")
    )
    file_ref_lines.append(ref_block(file_refs["ext:PrivacyInfo.xcprivacy"], "text.xml", "PrivacyInfo.xcprivacy"))
    file_ref_lines.append(ref_block(file_refs["ext:Info.plist"], "text.plist.xml", "Info.plist"))
    file_ref_lines.append(
        ref_block(file_refs["ext:entitlements"], "text.plist.entitlements", "ShareExtension.entitlements")
    )
    file_ref_lines.append(
        "\t\t"
        + app_product
        + " /* VoiceMemoTranscript.app */ = {\n"
        + "\t\t\tisa = PBXFileReference;\n"
        + "\t\t\texplicitFileType = wrapper.application;\n"
        + "\t\t\tincludeInIndex = 0;\n"
        + "\t\t\tpath = VoiceMemoTranscript.app;\n"
        + "\t\t\tsourceTree = BUILT_PRODUCTS_DIR;\n"
        + "\t\t};"
    )
    file_ref_lines.append(
        "\t\t"
        + ext_product
        + " /* ShareExtension.appex */ = {\n"
        + "\t\t\tisa = PBXFileReference;\n"
        + '\t\t\texplicitFileType = "wrapper.app-extension";\n'
        + "\t\t\tincludeInIndex = 0;\n"
        + "\t\t\tpath = ShareExtension.appex;\n"
        + "\t\t\tsourceTree = BUILT_PRODUCTS_DIR;\n"
        + "\t\t};"
    )

    build_lines = []
    for build_id, ref, key in build_files:
        name = key.split(":", 1)[-1]
        build_lines.append(
            f"\t\t{build_id} /* {name} in Sources */ = {{\n"
            f"\t\t\tisa = PBXBuildFile;\n"
            f"\t\t\tfileRef = {ref} /* {name} */;\n"
            f"\t\t}};"
        )
    build_lines.append(
        f"\t\t{embed_build} /* ShareExtension.appex in Embed Foundation Extensions */ = {{\n"
        f"\t\t\tisa = PBXBuildFile;\n"
        f"\t\t\tfileRef = {ext_product} /* ShareExtension.appex */;\n"
        f"\t\t\tsettings = {{ATTRIBUTES = (CodeSignOnCopy, RemoveHeadersOnCopy, ); }};\n"
        f"\t\t}};"
    )

    def phase(phase_id: str, isa: str, file_ids: list[str], comment: str) -> str:
        files = "\n".join(f"\t\t\t\t{item} /* {comment} */," for item in file_ids)
        return (
            f"\t\t{phase_id} /* {isa} */ = {{\n"
            f"\t\t\tisa = {isa};\n"
            f"\t\t\tbuildActionMask = 2147483647;\n"
            f"\t\t\tfiles = (\n{files}\n\t\t\t);\n"
            f"\t\t\trunOnlyForDeploymentPostprocessing = 0;\n"
            f"\t\t}};"
        )

    def group(group_id: str, name: str, children: list[tuple[str, str]], path: str | None) -> str:
        body = "\n".join(f"\t\t\t\t{child} /* {label} */," for child, label in children)
        path_line = f"\t\t\tpath = {scalar(path)};\n" if path else f"\t\t\tname = {scalar(name)};\n"
        name_line = "" if path else ""
        display = f"\t\t\tname = {scalar(name)};\n" if path else ""
        return (
            f"\t\t{group_id} /* {name} */ = {{\n"
            f"\t\t\tisa = PBXGroup;\n"
            f"\t\t\tchildren = (\n{body}\n\t\t\t);\n"
            f"{display}{path_line}"
            f'\t\t\tsourceTree = "<group>";\n'
            f"\t\t}};"
        )

    app_children = [(file_refs[f"app:{name}"], name) for name in app_sources]
    app_children += [
        (file_refs["app:Assets.xcassets"], "Assets.xcassets"),
        (file_refs["app:PrivacyInfo.xcprivacy"], "PrivacyInfo.xcprivacy"),
        (file_refs["app:Info.plist"], "Info.plist"),
        (file_refs["app:entitlements"], "VoiceMemoTranscript.entitlements"),
    ]
    ext_children = [(file_refs[f"ext:{name}"], name) for name in ext_sources]
    ext_children += [
        (file_refs["ext:PrivacyInfo.xcprivacy"], "PrivacyInfo.xcprivacy"),
        (file_refs["ext:Info.plist"], "Info.plist"),
        (file_refs["ext:entitlements"], "ShareExtension.entitlements"),
    ]
    shared_children = [(file_refs[f"shared:{name}"], name) for name in shared_sources]
    product_children = [
        (app_product, "VoiceMemoTranscript.app"),
        (ext_product, "ShareExtension.appex"),
    ]
    main_children = [
        (app_group, "VoiceMemoTranscript"),
        (ext_group, "ShareExtension"),
        (shared_group, "Shared"),
        (products_group, "Products"),
    ]

    project_common = [
        ("ALWAYS_SEARCH_USER_PATHS", "NO"),
        ("CLANG_ANALYZER_NONNULL", "YES"),
        ("CLANG_ENABLE_MODULES", "YES"),
        ("CLANG_ENABLE_OBJC_ARC", "YES"),
        ("CLANG_WARN_BLOCK_CAPTURE_AUTORELEASING", "YES"),
        ("CLANG_WARN_BOOL_CONVERSION", "YES"),
        ("CLANG_WARN_COMMA", "YES"),
        ("CLANG_WARN_CONSTANT_CONVERSION", "YES"),
        ("CLANG_WARN_DEPRECATED_OBJC_IMPLEMENTATIONS", "YES"),
        ("CLANG_WARN_EMPTY_BODY", "YES"),
        ("CLANG_WARN_ENUM_CONVERSION", "YES"),
        ("CLANG_WARN_INFINITE_RECURSION", "YES"),
        ("CLANG_WARN_INT_CONVERSION", "YES"),
        ("CLANG_WARN_NON_LITERAL_NULL_CONVERSION", "YES"),
        ("CLANG_WARN_OBJC_IMPLICIT_RETAIN_SELF", "YES"),
        ("CLANG_WARN_OBJC_LITERAL_CONVERSION", "YES"),
        ("CLANG_WARN_RANGE_LOOP_ANALYSIS", "YES"),
        ("CLANG_WARN_STRICT_PROTOTYPES", "YES"),
        ("CLANG_WARN_SUSPICIOUS_MOVE", "YES"),
        ("CLANG_WARN_UNREACHABLE_CODE", "YES"),
        ("CLANG_WARN__DUPLICATE_METHOD_MATCH", "YES"),
        ("COPY_PHASE_STRIP", "NO"),
        ("ENABLE_NS_ASSERTIONS", "YES"),
        ("ENABLE_STRICT_OBJC_MSGSEND", "YES"),
        ("ENABLE_USER_SCRIPT_SANDBOXING", "YES"),
        ("GCC_C_LANGUAGE_STANDARD", "gnu17"),
        ("GCC_NO_COMMON_BLOCKS", "YES"),
        ("GCC_WARN_64_TO_32_BIT_CONVERSION", "YES"),
        ("GCC_WARN_ABOUT_RETURN_TYPE", "YES_ERROR"),
        ("GCC_WARN_UNDECLARED_SELECTOR", "YES"),
        ("GCC_WARN_UNINITIALIZED_AUTOS", "YES_AGGRESSIVE"),
        ("GCC_WARN_UNUSED_FUNCTION", "YES"),
        ("GCC_WARN_UNUSED_VARIABLE", "YES"),
        ("IPHONEOS_DEPLOYMENT_TARGET", "17.0"),
        ("MTL_FAST_MATH", "YES"),
        ("SDKROOT", "iphoneos"),
        ("SWIFT_VERSION", "5.0"),
        ("TARGETED_DEVICE_FAMILY", "1"),
    ]
    debug_extra = [
        ("DEBUG_INFORMATION_FORMAT", "dwarf"),
        ("ENABLE_TESTABILITY", "YES"),
        ("GCC_DYNAMIC_NO_PIC", "NO"),
        ("GCC_OPTIMIZATION_LEVEL", "0"),
        ("MTL_ENABLE_DEBUG_INFO", "INCLUDE_SOURCE"),
        ("ONLY_ACTIVE_ARCH", "YES"),
        ("SWIFT_ACTIVE_COMPILATION_CONDITIONS", "DEBUG"),
        ("SWIFT_OPTIMIZATION_LEVEL", "-Onone"),
    ]
    release_extra = [
        ("DEBUG_INFORMATION_FORMAT", "dwarf-with-dsym"),
        ("ENABLE_NS_ASSERTIONS", "NO"),
        ("MTL_ENABLE_DEBUG_INFO", "NO"),
        ("SWIFT_COMPILATION_MODE", "wholemodule"),
        ("SWIFT_OPTIMIZATION_LEVEL", "-O"),
        ("VALIDATE_PRODUCT", "NO"),
    ]

    app_common = [
        ("ASSETCATALOG_COMPILER_APPICON_NAME", "AppIcon"),
        ("ASSETCATALOG_COMPILER_GLOBAL_ACCENT_COLOR_NAME", "AccentColor"),
        ("CODE_SIGN_ENTITLEMENTS", "VoiceMemoTranscript/VoiceMemoTranscript.entitlements"),
        ("CODE_SIGN_STYLE", "Automatic"),
        ("CODE_SIGNING_REQUIRED", "NO"),
        ("CURRENT_PROJECT_VERSION", "1"),
        ("ENABLE_PREVIEWS", "YES"),
        ("GENERATE_INFOPLIST_FILE", "NO"),
        ("INFOPLIST_FILE", "VoiceMemoTranscript/Info.plist"),
        (
            "LD_RUNPATH_SEARCH_PATHS",
            ["$(inherited)", "@executable_path/Frameworks"],
        ),
        ("MARKETING_VERSION", "1.0"),
        ("PRODUCT_BUNDLE_IDENTIFIER", "com.pccoding666.voicememotranscript"),
        ("PRODUCT_NAME", "$(TARGET_NAME)"),
        ("SUPPORTED_PLATFORMS", "iphoneos iphonesimulator"),
        ("SUPPORTS_MACCATALYST", "NO"),
        ("TARGETED_DEVICE_FAMILY", "1"),
    ]
    ext_common = [
        ("APPLICATION_EXTENSION_API_ONLY", "YES"),
        ("CODE_SIGN_ENTITLEMENTS", "ShareExtension/ShareExtension.entitlements"),
        ("CODE_SIGN_STYLE", "Automatic"),
        ("CODE_SIGNING_REQUIRED", "NO"),
        ("CURRENT_PROJECT_VERSION", "1"),
        ("GENERATE_INFOPLIST_FILE", "NO"),
        ("INFOPLIST_FILE", "ShareExtension/Info.plist"),
        (
            "LD_RUNPATH_SEARCH_PATHS",
            ["$(inherited)", "@executable_path/Frameworks", "@executable_path/../../Frameworks"],
        ),
        ("MARKETING_VERSION", "1.0"),
        ("PRODUCT_BUNDLE_IDENTIFIER", "com.pccoding666.voicememotranscript.share"),
        ("PRODUCT_NAME", "$(TARGET_NAME)"),
        ("SKIP_INSTALL", "YES"),
        ("SUPPORTED_PLATFORMS", "iphoneos iphonesimulator"),
        ("TARGETED_DEVICE_FAMILY", "1"),
    ]

    def configuration(cfg_id: str, name: str, items: list[tuple[str, object]]) -> str:
        return (
            f"\t\t{cfg_id} /* {name} */ = {{\n"
            f"\t\t\tisa = XCBuildConfiguration;\n"
            f"\t\t\tbuildSettings = {settings_block(items)}\n"
            f"\t\t\tname = {name};\n"
            f"\t\t}};"
        )

    # settings_block ends with `};` and configuration wraps it. The line
    # `buildSettings = { ... };` needs a semicolon after the closing brace.
    # settings_block's last line is `};` without the assignment semicolon.
    # Fix by appending `;` in the template: `buildSettings = BLOCK;`
    # BLOCK already ends with `};`, so the result is `};` + we need `;` on that brace.
    # I'll adjust configuration() to replace the closing.

    def configuration_fixed(cfg_id: str, name: str, items: list[tuple[str, object]]) -> str:
        block = settings_block(items)
        if not block.endswith("};"):
            raise SystemExit("settings block must end with };")
        block = block[:-1]  # drop the final char of `};`? Wait, we want `};` then `;` => `};`
        # settings_block ends with `};`. We want `buildSettings = { ... };`
        # so the last two characters `};` stay and we add `;` => `};`
        # Last line is `\t\t\t};`. Adding `;` makes `\t\t\t};`
        block = block + ";"
        return (
            f"\t\t{cfg_id} /* {name} */ = {{\n"
            f"\t\t\tisa = XCBuildConfiguration;\n"
            f"\t\t\tbuildSettings = {block}\n"
            f"\t\t\tname = {name};\n"
            f"\t\t}};"
        )

    configs = [
        configuration_fixed(ids["cfg:project:Debug"], "Debug", project_common + debug_extra),
        configuration_fixed(
            ids["cfg:project:Release"],
            "Release",
            [item for item in project_common if item[0] != "ENABLE_NS_ASSERTIONS"] + release_extra,
        ),
        configuration_fixed(ids["cfg:app:Debug"], "Debug", app_common),
        configuration_fixed(ids["cfg:app:Release"], "Release", app_common),
        configuration_fixed(ids["cfg:ext:Debug"], "Debug", ext_common),
        configuration_fixed(ids["cfg:ext:Release"], "Release", ext_common),
    ]

    def cfg_list(list_id: str, debug_id: str, release_id: str) -> str:
        return (
            f"\t\t{list_id} /* Build configuration list */ = {{\n"
            f"\t\t\tisa = XCConfigurationList;\n"
            f"\t\t\tbuildConfigurations = (\n"
            f"\t\t\t\t{debug_id} /* Debug */,\n"
            f"\t\t\t\t{release_id} /* Release */,\n"
            f"\t\t\t);\n"
            f"\t\t\tdefaultConfigurationIsVisible = 0;\n"
            f"\t\t\tdefaultConfigurationName = Release;\n"
            f"\t\t}};"
        )

    pbx = f"""// !$*UTF8*$!
{{
\tarchiveVersion = 1;
\tclasses = {{
\t}};
\tobjectVersion = 56;
\tobjects = {{

/* Begin PBXBuildFile section */
{chr(10).join(build_lines)}
/* End PBXBuildFile section */

/* Begin PBXContainerItemProxy section */
\t\t{proxy_id} /* PBXContainerItemProxy */ = {{
\t\t\tisa = PBXContainerItemProxy;
\t\t\tcontainerPortal = {project_id} /* Project object */;
\t\t\tproxyType = 1;
\t\t\tremoteGlobalIDString = {ext_target};
\t\t\tremoteInfo = ShareExtension;
\t\t}};
/* End PBXContainerItemProxy section */

/* Begin PBXCopyFilesBuildPhase section */
\t\t{embed_phase} /* Embed Foundation Extensions */ = {{
\t\t\tisa = PBXCopyFilesBuildPhase;
\t\t\tbuildActionMask = 2147483647;
\t\t\tdstPath = "";
\t\t\tdstSubfolderSpec = 13;
\t\t\tfiles = (
\t\t\t\t{embed_build} /* ShareExtension.appex in Embed Foundation Extensions */,
\t\t\t);
\t\t\tname = "Embed Foundation Extensions";
\t\t\trunOnlyForDeploymentPostprocessing = 0;
\t\t}};
/* End PBXCopyFilesBuildPhase section */

/* Begin PBXFileReference section */
{chr(10).join(file_ref_lines)}
/* End PBXFileReference section */

/* Begin PBXFrameworksBuildPhase section */
{phase(app_frameworks_phase, "PBXFrameworksBuildPhase", [], "framework")}
{phase(ext_frameworks_phase, "PBXFrameworksBuildPhase", [], "framework")}
/* End PBXFrameworksBuildPhase section */

/* Begin PBXGroup section */
{group(app_group, "VoiceMemoTranscript", app_children, "VoiceMemoTranscript")}
{group(ext_group, "ShareExtension", ext_children, "ShareExtension")}
{group(shared_group, "Shared", shared_children, "Shared")}
{group(products_group, "Products", product_children, None)}
{group(main_group, "VoiceMemoTranscript", main_children, None)}
/* End PBXGroup section */

/* Begin PBXNativeTarget section */
\t\t{app_target} /* VoiceMemoTranscript */ = {{
\t\t\tisa = PBXNativeTarget;
\t\t\tbuildConfigurationList = {app_list} /* Build configuration list */;
\t\t\tbuildPhases = (
\t\t\t\t{app_sources_phase} /* PBXSourcesBuildPhase */,
\t\t\t\t{app_frameworks_phase} /* PBXFrameworksBuildPhase */,
\t\t\t\t{app_resources_phase} /* PBXResourcesBuildPhase */,
\t\t\t\t{embed_phase} /* Embed Foundation Extensions */,
\t\t\t);
\t\t\tbuildRules = (
\t\t\t);
\t\t\tdependencies = (
\t\t\t\t{dependency_id} /* PBXTargetDependency */,
\t\t\t);
\t\t\tname = VoiceMemoTranscript;
\t\t\tproductName = VoiceMemoTranscript;
\t\t\tproductReference = {app_product} /* VoiceMemoTranscript.app */;
\t\t\tproductType = "com.apple.product-type.application";
\t\t}};
\t\t{ext_target} /* ShareExtension */ = {{
\t\t\tisa = PBXNativeTarget;
\t\t\tbuildConfigurationList = {ext_list} /* Build configuration list */;
\t\t\tbuildPhases = (
\t\t\t\t{ext_sources_phase} /* PBXSourcesBuildPhase */,
\t\t\t\t{ext_frameworks_phase} /* PBXFrameworksBuildPhase */,
\t\t\t\t{ext_resources_phase} /* PBXResourcesBuildPhase */,
\t\t\t);
\t\t\tbuildRules = (
\t\t\t);
\t\t\tdependencies = (
\t\t\t);
\t\t\tname = ShareExtension;
\t\t\tproductName = ShareExtension;
\t\t\tproductReference = {ext_product} /* ShareExtension.appex */;
\t\t\tproductType = "com.apple.product-type.app-extension";
\t\t}};
/* End PBXNativeTarget section */

/* Begin PBXProject section */
\t\t{project_id} /* Project object */ = {{
\t\t\tisa = PBXProject;
\t\t\tattributes = {{
\t\t\t\tBuildIndependentTargetsInParallel = 1;
\t\t\t\tLastSwiftUpdateCheck = 1600;
\t\t\t\tLastUpgradeCheck = 1600;
\t\t\t\tORGANIZATIONNAME = PCcoding666;
\t\t\t\tTargetAttributes = {{
\t\t\t\t\t{app_target} = {{
\t\t\t\t\t\tCreatedOnToolsVersion = 16.0;
\t\t\t\t\t}};
\t\t\t\t\t{ext_target} = {{
\t\t\t\t\t\tCreatedOnToolsVersion = 16.0;
\t\t\t\t\t}};
\t\t\t\t}};
\t\t\t}};
\t\t\tbuildConfigurationList = {project_list} /* Build configuration list */;
\t\t\tcompatibilityVersion = "Xcode 14.0";
\t\t\tdevelopmentRegion = "zh-Hans";
\t\t\thasScannedForEncodings = 0;
\t\t\tknownRegions = (
\t\t\t\ten,
\t\t\t\tBase,
\t\t\t\t"zh-Hans",
\t\t\t);
\t\t\tmainGroup = {main_group};
\t\t\tproductRefGroup = {products_group} /* Products */;
\t\t\tprojectDirPath = "";
\t\t\tprojectRoot = "";
\t\t\ttargets = (
\t\t\t\t{app_target} /* VoiceMemoTranscript */,
\t\t\t\t{ext_target} /* ShareExtension */,
\t\t\t);
\t\t}};
/* End PBXProject section */

/* Begin PBXResourcesBuildPhase section */
{phase(app_resources_phase, "PBXResourcesBuildPhase", app_resource_builds, "resource")}
{phase(ext_resources_phase, "PBXResourcesBuildPhase", ext_resource_builds, "resource")}
/* End PBXResourcesBuildPhase section */

/* Begin PBXSourcesBuildPhase section */
{phase(app_sources_phase, "PBXSourcesBuildPhase", app_source_builds, "source")}
{phase(ext_sources_phase, "PBXSourcesBuildPhase", ext_source_builds, "source")}
/* End PBXSourcesBuildPhase section */

/* Begin PBXTargetDependency section */
\t\t{dependency_id} /* PBXTargetDependency */ = {{
\t\t\tisa = PBXTargetDependency;
\t\t\ttarget = {ext_target} /* ShareExtension */;
\t\t\ttargetProxy = {proxy_id} /* PBXContainerItemProxy */;
\t\t}};
/* End PBXTargetDependency section */

/* Begin XCBuildConfiguration section */
{chr(10).join(configs)}
/* End XCBuildConfiguration section */

/* Begin XCConfigurationList section */
{cfg_list(project_list, ids["cfg:project:Debug"], ids["cfg:project:Release"])}
{cfg_list(app_list, ids["cfg:app:Debug"], ids["cfg:app:Release"])}
{cfg_list(ext_list, ids["cfg:ext:Debug"], ids["cfg:ext:Release"])}
/* End XCConfigurationList section */
\t}};
\trootObject = {project_id} /* Project object */;
}}
"""
    # The f-string doubled braces. Verify brace balance.
    balance = 0
    for char in pbx:
        if char == "{":
            balance += 1
        elif char == "}":
            balance -= 1
            if balance < 0:
                raise SystemExit("extra closing brace")
    if balance != 0:
        raise SystemExit(f"unbalanced braces: {balance}")

    unique = list(ids.values())
    if len(unique) != len(set(unique)):
        raise SystemExit("duplicate object ids")

    project_dir = PROJECT
    project_dir.mkdir(parents=True, exist_ok=True)
    (project_dir / "project.pbxproj").write_text(pbx, encoding="utf-8")
    workspace = project_dir / "project.xcworkspace"
    workspace.mkdir(exist_ok=True)
    (workspace / "contents.xcworkspacedata").write_text(
        """<?xml version="1.0" encoding="UTF-8"?>
<Workspace
   version = "1.0">
   <FileRef
      location = "self:">
   </FileRef>
</Workspace>
""",
        encoding="utf-8",
    )
    schemes = project_dir / "xcshareddata" / "xcschemes"
    schemes.mkdir(parents=True, exist_ok=True)
    (schemes / "VoiceMemoTranscript.xcscheme").write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<Scheme
   LastUpgradeVersion = "1600"
   version = "1.7">
   <BuildAction
      parallelizeBuildables = "YES"
      buildImplicitDependencies = "YES">
      <BuildActionEntries>
         <BuildActionEntry
            buildForTesting = "YES"
            buildForRunning = "YES"
            buildForProfiling = "YES"
            buildForArchiving = "YES"
            buildForAnalyzing = "YES">
            <BuildableReference
               BuildableIdentifier = "primary"
               BlueprintIdentifier = "{app_target}"
               BuildableName = "VoiceMemoTranscript.app"
               BlueprintName = "VoiceMemoTranscript"
               ReferencedContainer = "container:VoiceMemoTranscript.xcodeproj">
            </BuildableReference>
         </BuildActionEntry>
         <BuildActionEntry
            buildForTesting = "YES"
            buildForRunning = "NO"
            buildForProfiling = "NO"
            buildForArchiving = "NO"
            buildForAnalyzing = "YES">
            <BuildableReference
               BuildableIdentifier = "primary"
               BlueprintIdentifier = "{ext_target}"
               BuildableName = "ShareExtension.appex"
               BlueprintName = "ShareExtension"
               ReferencedContainer = "container:VoiceMemoTranscript.xcodeproj">
            </BuildableReference>
         </BuildActionEntry>
      </BuildActionEntries>
   </BuildAction>
   <TestAction
      buildConfiguration = "Debug"
      selectedDebuggerIdentifier = "Xcode.DebuggerFoundation.Debugger.LLDB"
      selectedLauncherIdentifier = "Xcode.DebuggerFoundation.Launcher.LLDB"
      shouldUseLaunchSchemeArgsEnv = "YES">
   </TestAction>
   <LaunchAction
      buildConfiguration = "Debug"
      selectedDebuggerIdentifier = "Xcode.DebuggerFoundation.Debugger.LLDB"
      selectedLauncherIdentifier = "Xcode.DebuggerFoundation.Launcher.LLDB"
      launchStyle = "0"
      useCustomWorkingDirectory = "NO"
      ignoresPersistentStateOnLaunch = "NO"
      debugDocumentVersioning = "YES"
      debugServiceExtension = "internal"
      allowLocationSimulation = "YES">
      <BuildableProductRunnable
         runnableDebuggingMode = "0">
         <BuildableReference
            BuildableIdentifier = "primary"
            BlueprintIdentifier = "{app_target}"
            BuildableName = "VoiceMemoTranscript.app"
            BlueprintName = "VoiceMemoTranscript"
            ReferencedContainer = "container:VoiceMemoTranscript.xcodeproj">
         </BuildableReference>
      </BuildableProductRunnable>
   </LaunchAction>
   <ProfileAction
      buildConfiguration = "Release"
      shouldUseLaunchSchemeArgsEnv = "YES"
      savedToolIdentifier = ""
      useCustomWorkingDirectory = "NO"
      debugDocumentVersioning = "YES">
      <BuildableProductRunnable
         runnableDebuggingMode = "0">
         <BuildableReference
            BuildableIdentifier = "primary"
            BlueprintIdentifier = "{app_target}"
            BuildableName = "VoiceMemoTranscript.app"
            BlueprintName = "VoiceMemoTranscript"
            ReferencedContainer = "container:VoiceMemoTranscript.xcodeproj">
         </BuildableReference>
      </BuildableProductRunnable>
   </ProfileAction>
   <AnalyzeAction
      buildConfiguration = "Debug">
   </AnalyzeAction>
   <ArchiveAction
      buildConfiguration = "Release"
      revealArchiveInOrganizer = "YES">
   </ArchiveAction>
</Scheme>
""",
        encoding="utf-8",
    )
    print(f"wrote {project_dir / 'project.pbxproj'}")


if __name__ == "__main__":
    main()
