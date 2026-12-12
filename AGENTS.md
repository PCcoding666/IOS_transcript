# AGENTS.md

Voice Memo Transcript — iPhone app that imports Voice Memos recordings and produces speaker-diarized transcripts. Backend (Python) + iOS (Swift). Default branch: `main`.

## Commands

- Backend tests: `cd backend && python -m pytest`
- iOS unsigned build: see `.github/workflows/ios.yml` (`xcodebuild` with signing disabled)

## Issue 流程

1. **方案与复核**（`plan-proposed`）。方案写在 issue 正文（目标、场景、方案、验收标准）。`issues: opened` 触发 `.github/workflows/issue-notify.yml` 通知 Grok Bot（secrets：`GROKBOT_ISSUE_WEBHOOK_URL`、`GROKBOT_ISSUE_WEBHOOK_AUTH`）。复核评论以 `<!-- grokbot:plan-review v1 verdict=… -->` 开头。指令见 `docs/agents/grok-bot-prompt.md`。不要在 issue 里贴录音原文中的敏感隐私、密钥或未脱敏标识。
2. **开工**（`in-progress`）。维护者回复「开工」后，从最新 `origin/main` 开分支，跑 backend pytest / 必要的 iOS 构建，向 `main` 开 PR（`Closes #<n>`），分开写本地测试、Actions、线上运行、用户验收。不要改动无关的已开 PR。
3. **审查**（`in-review`）。Backend / iOS workflow 与独立审查。
4. **合并**（`ready-to-merge`）。维护者确认后 squash 合并。`main` 上 Backend workflow 结束后 `deploy-notify.yml` 通知 Grok Bot 只读跟进（`<!-- grokbot:deploy v1 status=… -->`）。iOS workflow 另行关注；TestFlight / App Store 上传需维护者单独授权。

阶段标签：`plan-proposed`、`in-progress`、`in-review`、`ready-to-merge`。
