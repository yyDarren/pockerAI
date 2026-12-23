# 翎问 WingQuery

翎问是一款 Windows 桌面知识库问答助手。它使用本地大模型，结合上传的附件以及已导入的技术资料回答问题。界面使用 PyQt5 开发，长期资料由独立的知识库服务器加工，客户端负责导入和检索。

## 业务功能

| 功能 | 说明 |
| --- | --- |
| 大模型对话 | 支持 Qwen3 14B 文本模型和带视觉投影的 Qwen3-VL 4B 图文模型。模型回复实时显示。 |
| 技能知识库 | 按技能组织资料。提问时从选中的技能中离线检索最相关的最多 5 个片段，并将可用片段交给模型参考。 |
| 引用溯源 | 点击回答中的 `[知识1]` 可查看资料名称和片段原文。`[知识1][知识3]` 中的每条引用可以单独打开。 |
| 文件和图片问答 | 支持上传文档、表格和图片，用于当前会话中的总结、分析和追问。 |
| 会话管理 | 支持新建会话、查看和删除历史、复制回复，以及开关上下文。模型返回思考内容时，会在正式回答上方单独展示，生成结束后自动折叠，点击「思考过程」可重新展开。 |

## 模型名称说明

| 文件或目录 | 作用 |
| --- | --- |
| `Qwen3-14B-Q4_K_M.gguf` | Qwen3 文本模型，约 140 亿参数。项目默认配置使用此文件，可处理文本问答、文档总结和知识库问答。 |
| `Qwen3VL-4B-Instruct-Q4_K_M.gguf` | Qwen3-VL 图文模型，约 40 亿参数。配合对应的视觉投影文件后可以分析图片，也可以用于文本对话。 |
| `mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf` | Qwen3-VL 4B 的视觉投影文件，用于将图片特征接入语言模型。 |
| `bge-large-zh-v1.5/` | 中文文本向量模型。客户端用它将实时提问转换为向量，检索已导入的知识库片段。 |

文件名中的 `VL` 表示支持视觉和语言输入，`Instruct` 表示经过指令微调。`Q4_K_M` 和 `Q8_0` 是量化类型，分别以 4 位和 8 位量化为主，`.gguf` 是模型文件格式。选择下拉框中的「本地模型」时，程序加载 `configs/config.ini` 中 `[model]` 段的 `path` 所指定的 GGUF 文件。

## 启动软件

准备 Windows 64 位 Python 环境。需要显卡加速时，环境里的 `llama-cpp-python` 须支持对应的显卡后端。在工程目录中安装依赖。

```powershell
python -m pip install -r requirements.txt
```

将本地模型文件放入 `weights/`，在 `configs/config.ini` 的 `[model]` 段填写路径。使用技能知识库时，也将 BGE 模型放入 `weights/bge-large-zh-v1.5/`。然后运行客户端。

```powershell
python -X utf8 main.py
```

首次启动按提示输入授权码。有效期内重启可以直接进入，续期在「设置 → 授权管理」中完成。

## 使用方法

### 对话、附件和图片

1. 在输入框下方选择模型、设置是否启用上下文。有可用的知识库时，可以同时勾选多个技能。
2. 输入问题，按 `Enter` 发送，按 `Shift + Enter` 换行。生成中仍可输入新问题，有草稿时再次发送会终止上一条生成并提交新问题。输入框为空时，按 `Enter` 或点击暂停按钮可保留已输出的内容并停止生成。
3. 通过「上传附件」选择文件，也可以直接拖入输入框。可以只发送附件，由模型总结文档或分析图片。提交图片前请加载带视觉投影的 Qwen3-VL。

每次最多上传 5 个附件，每个不超过 20 MiB。支持 TXT、Markdown、LOG、CSV、TSV、JSON、PDF、DOCX、XLSX，以及 PNG、JPEG、WebP 和静态 GIF。单张图片最多 4,000 万像素。

客户端提取 PDF 的文字层、DOCX 的正文和表格、XLSX 的单元格内容。单份文件最多提取 12 万字符，PDF 最多 200 页，XLSX 每张表最多 10,000 行和 100 列。扫描件可先在知识库服务器进行 OCR，或转成图片后使用视觉模型提问。

### 切换本地模型

在 `configs/config.ini` 中修改 `[model]` 的 `path`。使用 Qwen3-VL 时，可通过 `mmproj_path` 指定投影文件。留空时，程序会在 `Qwen3VL-4B-Instruct-` 开头的 GGUF 文件旁查找 `mmproj-Qwen3VL-4B-Instruct-Q8_0.gguf`。未找到投影文件时可以进行文本对话。修改后选择「本地模型」，再点击「重新加载本地模型」或重启软件。

### 导入和使用技能知识库

1. 在同级的 `pockerAIServer` 工程启动 Flask 工作台，上传资料，填写自定义技能名称和切片长度，默认每片 320 tokens。核对解析和切片结果，可在网页上修正后导出 `.kbpack`。服务器可处理扫描 PDF 的 OCR。参见[知识库服务器使用说明](../pockerAIServer/README.md)。
2. 在客户端打开「设置 → 知识库 → 导入已处理知识包」，选择服务器导出的 `.kbpack` 或 `.sqlite3`。导入会增量合并，并跳过同技能下同名、内容一致的资料。
3. 回到对话页，在模型选择右侧的「技能」下拉框勾选需要检索的资料范围，再提交问题。有资料的技能才会出现，新建会话会清除勾选。
4. 展开回答上方的「思考过程」可查看知识库检索来源，也可以点击正文中的知识引用编号预览片段。

服务器负责资料解析、切片和向量化。导入后，客户端在 CPU 上用 `bge-large-zh-v1.5` 将实时问题转为向量，直接查询本地 `data/knowledge.sqlite3`，无需连接知识库服务器。客户端和服务器应使用同一套 BGE 权重。客户端的 BGE 目录需包含 `config.json`、`tokenizer.json` 和 `model.safetensors`。

## 主要配置

### 配置和数据路径

以下路径以工程目录为基准。

| 用途 | 路径 |
| --- | --- |
| 配置和授权 | `configs/config.ini` |
| GGUF 和视觉投影 | `weights/` |
| BGE 模型 | `weights/bge-large-zh-v1.5/` |
| 历史会话和图片 | `data/conversations.json`、`data/images/` |
| 知识库索引 | `data/knowledge.sqlite3` |
| 本地推理日志 | `logs/model.log` |

### 界面、本地模型和回答参数

以下是 `config.ini` 的配置示例。修改 `title` 后重启程序即可更新主窗口标题，授权窗口也会使用该名称。

```ini
[ui]
title = 翎问 WingQuery · 本地知识库问答助手

[model]
path = weights/Qwen3-14B-Q4_K_M.gguf
device = auto
n_ctx = 8192
n_threads = 0

[chat]
max_tokens = 4096
temperature = 0.7
use_context = True
system_prompt = 你是一个友好、严谨的中文助手。请直接回答用户的问题，不要编造事实。

[license]
validity_months = 3
warning_days = 7
```

| 配置项 | 用途 |
| --- | --- |
| `[ui]` `title` | 界面标题。旧配置未填写时显示「本地智能助手 · PockerAI」。 |
| `[model]` `path` | GGUF 模型文件，支持相对于工程目录的路径或绝对路径。 |
| `[model]` `mmproj_path` | Qwen3-VL 的视觉投影文件路径。使用图像输入时需配套投影文件。 |
| `[model]` `device` | `auto` 优先使用可用显卡，显存不足时尝试减少 GPU 加载层数，其余层放在 CPU，显卡加载失败时回退到 CPU。`cpu` 强制使用 CPU。 |
| `[model]` `n_ctx` 和 `n_threads` | 模型上下文长度及 CPU 线程数。`n_threads = 0` 由程序选择线程数。 |
| `[chat]` `max_tokens` 和 `temperature` | 最大输出长度和回答温度。最大输出可在设置页修改，上限为 8,192，且不能超过 `n_ctx` 的一半。 |
| `[chat]` `use_context` 和 `system_prompt` | 是否在请求中携带历史对话，以及发送给模型的系统提示词。模型和技能选择也由程序写回该段。 |
| `[license]` `validity_months` 和 `warning_days` | 新授权或续期的有效月数，以及到期提醒提前天数。授权记录由程序更新。 |

## 工程结构

| 文件或目录 | 职责 |
| --- | --- |
| `main.py` | 启动客户端，初始化界面和授权流程。 |
| `pocker_ai/window.py`、`widgets.py`、`settings.py` | 对话主界面、回复与引用展示、配置弹窗。 |
| `pocker_ai/config.py`、`paths.py` | 读取和保存 INI，解析模型和数据路径。 |
| `pocker_ai/backend.py`、`workers.py` | 本地模型子进程和流式推理任务。 |
| `pocker_ai/knowledge.py`、`knowledge_ui.py` | 知识包导入、技能管理、问题向量化和本地检索。 |
| `pocker_ai/attachments.py`、`image_files.py`、`history.py` | 文档提取、图片缓存、会话和上下文管理。 |
