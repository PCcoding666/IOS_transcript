# 语音转写

把 iPhone「语音备忘录」里的录音导入进来，用阿里云百炼 Qwen-Audio 3.1 做带说话人分离的转写，再根据转写文本生成摘要。

An iPhone app that imports a Voice Memo, transcribes it with speaker diarization, and summarizes the transcript text. The Bailian API key stays on the backend.

本仓库是 v1：SwiftUI App、分享扩展、一个小型后端，以及 CI。还不能直接装到真机或 TestFlight，签名步骤见文末。

## 这个 App 做什么

1. 导入一条已经录好的语音备忘录。
2. 后端把音频转成单声道，再按时长选择转写模型，并打开说话人分离。
3. 转写完成后，用文本模型根据转写文字写摘要（要点和结论）。音频只上传转写这一次，摘要不会再次发送音频。

v1 不做实时流式识别，也不会自动同步语音备忘录资料库。iOS 没有类似 PhotoKit 的公开接口可以读取语音备忘录，所以这里不访问 `/private/var/mobile/Media/Recordings/` 或任何其他私有路径，也不使用私有 API。

官方导入方式：

- [分享一条录音](https://support.apple.com/guide/iphone/share-a-recording-iph3d6dc359/ios)
- [把录音存储到「文件」](https://support.apple.com/guide/iphone/export-a-recording-to-files-iph831c37815/ios)

## 仓库结构

```
backend/                 FastAPI 服务、请求组装和测试
ios/VoiceMemoTranscript/ 主 App（SwiftUI）
ios/ShareExtension/      分享扩展
ios/Shared/              App Group 收件箱，主 App 和扩展共用
ios/VoiceMemoTranscript.xcodeproj
.github/workflows/       后端测试，以及不签名的 iOS 编译
.env.example             环境变量占位符，没有真实密钥
```

`ios/gen_xcodeproj.py` 用来重新生成 Xcode 工程。日常开发直接打开 `VoiceMemoTranscript.xcodeproj`。

## 两种导入方式

### 从语音备忘录分享

1. 打开「语音备忘录」，进入一条录音。
2. 点分享按钮，选择「语音转写」。
3. 分享扩展把音频复制到 App Group，不会自己上传。
4. 打开「语音转写」。App 从 App Group 取出录音，上传到你配置的后端，并开始转写。

分享扩展和主 App 使用同一个 App Group：`group.com.pccoding666.voicememotranscript`。真机上要在开发者门户注册这个 Group，只靠自定义 URL 不够。

### 先导出到「文件」

1. 在语音备忘录里把录音存储到「文件」（通常是 `.m4a`）。
2. 打开「语音转写」，点右上角文件夹按钮，从文档选择器选中该文件。

文件导入不依赖 App Group。

## 上传中断后会继续

长录音用系统的后台传输上传，不再用会在 App 挂起时断开的普通 `URLSession`。离开 App 或锁屏后，这次上传会继续，直到 iOS 还允许为止。连接中途断开（屏幕上的「网络连接已中断。」）时，App 会自动再传，一共最多 5 次，间隔大约 2、4、8、16 秒。回到前台或重新打开 App 时，还在上传的录音会接着传，不会一打开就变成失败。

服务器用 JSON 明确拒绝的请求（例如不支持的文件类型）会马上显示失败，不会一直重试。详情里的「重新转写」仍会把次数清掉并从头再传。

从多任务界面划掉 App 时，系统会取消这次后台传输。下次打开后，如果还没到 5 次，会再试。手机重启后、第一次解锁之前，锁屏状态下系统读不了录音文件，这次传输也会停。这些都要装上新的 App 才生效，不需要改后端。

## 转写和摘要

模型以百炼文档为准：

- 不超过 5 分钟（含刚好 5 分钟）：`qwen-audio-3.1-asr-flash`，`speaker_diarization_enabled: true`。音频用 Base64 Data URI 或 URL，m4a 可用。
- 长于 5 分钟、不超过 12 小时：`qwen-audio-3.1-asr-flash-filetrans`，`diarization_enabled: true`，只提交公网 URL。
- 不使用 `qwen-audio-3.1-asr-flash-message`。那是短语音消息的实时输入，不适合这里的说话人分离。

说话人分离只支持单声道。后端在调用模型前用 ffmpeg 把文件转成 16 kHz、单声道 AAC（`.m4a`），包括本来就是单声道的文件。时长以原始文件为准，避免转码填充把 5 分钟边界判错。

长音频的公网 URL 来自对象存储。后端把单声道文件上传到阿里云 OSS（S3 兼容接口）或任何 S3 兼容存储，生成预签名 URL 或公开前缀，交给 filetrans。转写结束后会尝试删除这个临时对象。短音频不经过对象存储。

说话人分离建议不超过 2 小时。超过 2 小时仍会提交，并在结果里带一句警告；超过 12 小时会直接拒绝。

摘要默认调用文本模型 `qwen-plus`（可用 `SUMMARY_MODEL` 换成别的文本模型）。请求体只有转写文本。名字里带 `asr` 或 `audio` 的模型会被拒绝。

文档：

- [语音识别模型概览](https://help.aliyun.com/zh/model-studio/asr-model)
- [非实时语音识别](https://help.aliyun.com/zh/model-studio/non-realtime-speech-recognition-user-guide)

## API Key 放在哪里

百炼 / DashScope 的 API Key **只放在后端环境变量 `DASHSCOPE_API_KEY`**。

不要把它写进 iOS 工程、分享扩展、Info.plist、xcconfig，或任何会随 App 安装到手机上的文件。仓库里的 `.env.example` 只有占位符。不要提交 `.env`。

App 设置里的「App 口令」对应后端的 `APP_SHARED_TOKEN`。那是你自己的服务器口令，用来避免后端暴露在网上时代别人花掉你的额度。它不是百炼 Key。

## 运行后端

需要 Python 3.12 和 ffmpeg。

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp ../.env.example .env
# 编辑 .env，至少填上 DASHSCOPE_API_KEY 和 DASHSCOPE_API_BASE
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

macOS 可用 `brew install ffmpeg`。Ubuntu / Debian 可用 `sudo apt-get install ffmpeg`。

健康检查：`curl http://127.0.0.1:8000/health`。交互式文档：`http://127.0.0.1:8000/docs`。

模拟器可以把后端地址设为 `http://127.0.0.1:8000`。真机要填电脑的局域网地址，手机和电脑在同一网络，并且系统防火墙允许 8000 端口。Info.plist 在开发阶段允许 HTTP，方便连你自己的服务器；正式分发建议改成 HTTPS，并收紧 ATS。

接口：

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| GET | `/health` | 存活检查，不校验口令 |
| GET | `/v1/ping` | 校验 App 口令 |
| POST | `/v1/transcriptions` | 上传音频，返回任务 |
| GET | `/v1/transcriptions/{id}` | 查询任务 |

上传后马上返回 `202`。转写在服务进程里继续做。App 会轮询直到 `completed` 或 `failed`。任务状态存在内存里，重启后端会丢失进行中的任务。

没有识别到人声时，任务的 `status` 仍是 `failed`，这样只认识 `completed` / `failed` 的旧版 App 会停止轮询，而不会一直等到超时。响应额外带 `error_code`：`no_speech` 表示没有检测到人声，`error` 为「没有检测到人声」。连接失败、拒绝上传和上游报错的 `error_code` 不会是 `no_speech`。新版 App 把这一结果单独显示为中性的「没有检测到人声」，真正的失败仍显示红色「失败」。

5 分钟以内不需要对象存储。更长的录音必须配置 `OBJECT_STORAGE_*`，否则任务会失败并说明缺哪一类配置。

### 环境变量

| 变量 | 作用 |
| --- | --- |
| `DASHSCOPE_API_KEY` | 百炼 API Key。只在后端 |
| `DASHSCOPE_API_BASE` | 业务空间地址，例如 `https://YOUR_WORKSPACE_ID.cn-beijing.maas.aliyuncs.com/api/v1` |
| `ASR_SHORT_MODEL` | 必须是 `qwen-audio-3.1-asr-flash` |
| `ASR_LONG_MODEL` | 必须是 `qwen-audio-3.1-asr-flash-filetrans` |
| `SHORT_AUDIO_MAX_SECONDS` | 必须是 `300` |
| `SUMMARY_MODEL` | 摘要文本模型，默认 `qwen-plus` |
| `APP_SHARED_TOKEN` | 可选。App 与后端之间的口令 |
| `DATA_DIR` | 上传临时目录，默认 `./data` |
| `OBJECT_STORAGE_ENDPOINT` | S3 兼容端点，OSS 例：`https://oss-cn-beijing.aliyuncs.com` |
| `OBJECT_STORAGE_REGION` | 例如 `cn-beijing` |
| `OBJECT_STORAGE_BUCKET` | 桶名 |
| `OBJECT_STORAGE_ACCESS_KEY_ID` | 对象存储访问密钥 ID |
| `OBJECT_STORAGE_ACCESS_KEY_SECRET` | 对象存储访问密钥 |
| `OBJECT_STORAGE_URL_TTL_SECONDS` | 预签名 URL 有效期，默认 7200 |
| `OBJECT_STORAGE_ADDRESSING_STYLE` | `virtual` 或 `path`。OSS 一般用 `virtual` |
| `OBJECT_STORAGE_PUBLIC_BASE_URL` | 可选。桶公开读时用这个前缀，不再签名 |
| `FILETRANS_POLL_INTERVAL_SECONDS` | 查询长音频任务的间隔 |
| `FILETRANS_POLL_TIMEOUT_SECONDS` | 长音频任务最长等待，默认 1800 |

业务空间 ID 在百炼控制台的业务空间详情里。各地域的 API Key 不通用，要和 `DASHSCOPE_API_BASE` 的地域一致。

对象存储上的文件必须能被百炼的服务器通过 HTTPS 下载。如果桶不是公开读，就使用预签名 URL，不要把访问密钥交给 App。

本地测试：

```bash
cd backend
python3 -m pytest
```

测试覆盖：按时长选择模型、两种说话人分离开关、单声道转码参数和真实 ffmpeg 混音、摘要请求只包含转写文本。测试不调用百炼，也不需要真实密钥。

## 打开 iOS 工程

在 Mac 上：

```bash
open ios/VoiceMemoTranscript.xcodeproj
```

选择 scheme `VoiceMemoTranscript`，目标是 iPhone 模拟器或真机。部署目标是 iOS 17。工程里没有填写 Apple Team ID。

Bundle ID 目前是占位符，真机签名前请改成你自己的：

- 主 App：`com.pccoding666.voicememotranscript`
- 分享扩展：`com.pccoding666.voicememotranscript.share`
- App Group：`group.com.pccoding666.voicememotranscript`

需要同时改这几处：两个 target 的 Bundle Identifier、两份 `.entitlements`，以及 `ios/Shared/AppGroup.swift` 里的 `identifier`。三处必须一致。

首次打开 App 后，点左上角齿轮，填写后端地址。模拟器用 `http://127.0.0.1:8000`。如果后端设置了 `APP_SHARED_TOKEN`，把同一个值填进「App 口令」。

## CI

- `.github/workflows/backend.yml`：Ubuntu 上安装 ffmpeg，跑后端测试。
- `.github/workflows/ios.yml`：macOS runner 上用 `CODE_SIGNING_ALLOWED=NO` 编译 App 和分享扩展。不需要付费签名证书。

CI 产物不能安装到真机。它只证明工程能编过。

## 以后装到真机或 TestFlight

这一步不在本 PR 里，需要你本机的 Apple Developer 账号：

1. 加入 Apple Developer Program。
2. 把上面的 Bundle ID 和 App Group 改成你账号里可以注册的标识，并在 Certificates, Identifiers & Profiles 里创建 App ID、扩展的 App ID，以及同一个 App Group。
3. 用 Xcode 打开工程。两个 target 都在 Signing & Capabilities 里选择你的 Team，Signing 使用 Automatic。不要把 Team ID 写回公开仓库，除非你确定要公开它。
4. 确认主 App 的 Embed Foundation Extensions 阶段勾了 Code Sign On Copy。工程里已经带了这个属性。
5. 确认两个 target 的 App Groups 能力都包含同一个 Group。entitlements 文件里已经写了占位 Group。
6. 用你的开发证书直接 Run 到自己的设备，或 Product → Archive 后通过 Organizer 上传 TestFlight。分发需要 Distribution 证书和对应的描述文件，由 Xcode 或 Apple 开发者网站生成，不要提交到 git。
7. 设备上的后端地址改成电脑或服务器的可达地址。正式环境使用 HTTPS。
8. 仍然不要把 `DASHSCOPE_API_KEY` 放进 App。手机只访问你的后端。

本仓库不包含描述文件、证书或 Team ID。没有这些文件也可以在 CI 里做无签名编译。
