# Verification workflows · 验证工作流

The current public source tree includes two inactive examples. They do not run when someone forks this repository, opens a pull request or pushes a commit. The [published test records](../acceptance-results.md) describe their own platforms and versions. They are independent of GitHub Actions.

| File | Intended use after separate workflow authorization |
| --- | --- |
| [ci.yml.example](ci.yml.example) | Run fixture tests, verify documentation and history, and build on isolated Windows, Linux and macOS runners. |
| [release.yml.example](release.yml.example) | Request a manual tag review. The reusable job can store a temporary installer artifact only in a private repository. It never creates a public release. |

A maintainer with permission to manage GitHub Actions can review the pinned actions, runner costs and job permissions before enabling either definition. The release job expects a reviewed verification workflow at `.github/workflows/ci.yml`. Neither example requires a model login, a code-signing identity or a project transcript.

公开源码中保留了持续集成与发布审核的完整模板。两份模板均未启用，不会自动发起构建或上传安装包。现有[验收记录](../acceptance-results.md)标明了实际的版本和运行环境。

[Build and test guide](../build-pipeline.md) · [项目首页](../../README.md)
