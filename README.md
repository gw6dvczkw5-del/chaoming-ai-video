# 朝明AI 商家视频工作台 · 免费开源版

面向门店经营者和视频制作者的本地剪辑工作台。用浏览器整理实拍素材、编排镜头、编辑口播和字幕，调用本机 FFmpeg 合成视频。界面为简体中文。

| 入口 | 用途 |
| --- | --- |
| 门店宣传片 | 选择模板、补充卖点、安排素材、调整字幕和配乐。支持按参考视频拆分节奏，逐镜核对实拍画面。 |
| 人物口播 | 填写台词，上传人物照片和参考声音，检查分镜与时长。云端口播需自行配置服务。 |
| 参考视频对口型 | 使用有权处理的视频、音频与照片，按所选服务的能力提交任务。 |
| 客户管理 | 审核本机测试账号、设置预算和服务。客户创作空间使用独立项目数据。 |

## 从这里开始

**1.1.0 全部软件功能免费，无需购买、发码、激活或续费。** 使用本地剪辑、字幕和导出不需要云端密钥。使用云端写稿、识别、配音或视频生成时，由使用者配置自己的服务并承担相应费用。

- **Windows 64 位安装包**　打开[最新版下载页](https://github.com/gw6dvczkw5-del/chaoming-ai-video/releases/latest)，在页面下方的「Assets」中点击文件名以 .exe 结尾的安装包。下载后核对发布页上的 SHA-256，双击运行并选择「一键安装」。本版未附 Windows 发行者签名。安装程序面向当前用户，默认创建工作台快捷方式，并在开始菜单提供客户管理入口。
- **已有 Python**　按下面的命令运行源码。完整功能和 Windows 安装器源码均在本仓库。
- **只想拼接、加字幕和配乐**　也可以使用[轻量单机剪辑器](basic/README.md)。

首次打开完整工作台时，如未检测到 FFmpeg 和 ffprobe，请按页面提示下载并校验组件，或将带 libx264 和 libass 的 [FFmpeg](https://ffmpeg.org/download.html) 及 ffprobe 加入 PATH 后重新启动。自动下载约 114 MB，使用 GitHub 上的 GyanD Windows 构建。组件准备好后即可进入首页。

## 从源码启动

建议使用 Windows 10 或 11、64 位 Python 3.12。在根目录打开 PowerShell，执行以下命令。

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -X utf8 run.py
~~~

制作端默认位于 [127.0.0.1:8836](http://127.0.0.1:8836/)。终端方式可用 Ctrl+C 停止。端口冲突时可加上 --port 8936，管理命令也使用同一个端口。需要无浏览器启动时可运行 run.py start。

在准备好 FFmpeg 和 ffprobe 的终端，可运行隔离自检，使用临时文件生成 4 秒测试片，并核验页面、账号审批和本地管理登录。

~~~powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest test_workbench -v
~~~

**自己做一条**可以在门店宣传片里建一份门店档案，上传已获授权的实拍，手动选镜并调整切点。使用自己的旁白或配乐时，先试听，再预览导出。模板提供结构建议，涉及价格、优惠和商品事实的内容请自行核对。

## 本机客户演示

1. 保持服务运行，另开一个终端，在项目目录执行 `.\.venv\Scripts\python.exe -X utf8 run.py admin`。启动器会用一次性票据打开本机管理页面。
2. 在另一个浏览器配置文件中打开 [客户创作空间](http://127.0.0.1:8836/customer)，用自己的测试手机号注册并设置密码。
3. 在管理页审核申请。通过后再到客户窗口登录。使用不同浏览器配置文件可以分开管理员与客户的会话。

## 数据、素材与可选服务

- 默认数据目录是 `%LOCALAPPDATA%\ChaomingAI\VideoOpen\data`。安装和源码启动共用此目录。请先备份再升级，其他版本的作品、设置与客户数据不会自动迁移。
- 只在本机回环地址监听。请勿把制作端、管理端或默认端口直接暴露到公网。仓库中的客户网关、队列和备份代码供单独评估，启动命令不会开通公网服务。
- 仓库不附带客户资料、历史作品、密钥、音乐、音色、人像、模型权重或商业字体。音乐与样音清单初始为空。可上传自己有权使用的文件。标题可使用本机可用的中文字体，也可用 `CHAOMING_FONT` 指向本地中文字体文件。
- 云端视频、配音及写稿服务需自备账号、权限与额度。按管理页提示配置，部分密钥存储依赖 Windows 当前用户的 DPAPI。看图、写稿、语音、口型等功能可能将相应内容提交给所选服务商并产生费用。不要把密钥写入源码、问题报告或提交记录。
- HEIC、语音识别、字幕检查和本地画面识别依赖额外组件。相关入口分别见 `photo_upload.py`、`creator_media_worker.py`、`photo_caption_check.py`、`reference_guide_vision.py`。图像识别加载器需要与校验清单匹配的模型、类别与向量文件。安装基础依赖后仍须自行准备这些资源。
- 建议使用自己上传的参考视频。任何第三方链接解析、发布工具或本机 AI 客户端都需独立配置并遵守平台规则。

## 开源版范围

该版本用独立的源码实现照片口播表单、媒体工具和部分合成逻辑。保留本地录音与上传，不读取第三方桌面软件的登录会话。旧版外部分享、历史样音库、单镜重做和照片换背景未在当前开源版开放。云端生成接口需要在自己的环境中验证。仓库没有任何客户可直接使用的付费额度。

## 构建 Windows 安装包

从干净的 Git 工作树构建。需要 Git、PowerShell、.NET Framework 4.8 和 Python 3.12 x64。将 $out 设为仓库外的新目录。在 $out\core\runtime 内解压已校验的 CPython 3.12.10 embeddable x64，保留许可证。将 python312._pth 的内容按行设为如下六行。

~~~text
python312.zip
.
..\app
..\vendor
..
import site
~~~

用独立 Python 将依赖安装到 vendor。安装器从 Git 已跟踪的 app 文件中打包应用源代码，并从 runtime 与 vendor 收集运行依赖。不要把账号、模型、项目和自用媒体放入这些目录。

~~~powershell
py -3.12 -m pip install --only-binary=:all: --no-compile --target "$out/core/vendor" -r requirements.txt
& ./packaging/compile.ps1 -Launcher -OutFile "$out/core/Launcher.exe"
& "$out/core/runtime/python.exe" -X utf8 -B ./packaging/build_payload.py "$out/core" "$out/payload.zip"
& ./packaging/compile.ps1 -Installer -Payload "$out/payload.zip" -OutFile "$out/Chaoming-Open-1.1.0.exe"
~~~

## 代码许可

本仓库源码采用 [MIT 许可](LICENSE)。第三方依赖、模型、素材和在线服务各自适用原有条款。使用人像、声音和参考视频前，请取得相应授权。
