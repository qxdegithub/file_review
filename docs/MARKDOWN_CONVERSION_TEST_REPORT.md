# 文件识别与转 Markdown 测试报告

- 报告日期：2026-12-24
- 测试范围：当前已实现的文件识别、Markdown 转换、OCR 降级、安全拒绝及原文定位
- 测试文件：`backend/tests/test_markdown_conversion_matrix.py`
- 执行环境：Docker 29.8.2、Python 3.12.15、pytest 9.2.0、pypdf 6.21.4、Tesseract 5.5.0
- 总结论：**通过**

## 1. 执行结果

执行命令：

```bash
UV_CACHE_DIR=/tmp/file-review-uv-cache \
  uv run pytest backend/tests --junitxml=/tmp/file-review-junit.xml -q
```

全量后端结果：

| 指标 | 结果 |
| --- | ---: |
| 自动执行用例 | 62 |
| 通过 | 62 |
| 失败 | 0 |
| 错误 | 0 |
| 跳过 | 0 |
| JUnit 记录耗时 | 3.133 秒 |

本次转换矩阵包含 **21 个测试编号、28 个 pytest 运行用例**，全部通过。其余 34 个用例覆盖用户隔离、法务/审批流转、知识发布、规则、检索、Diff、风险与 Trace。Docker 测试容器另外真实执行了 PNG 与扫描 PDF 的 Tesseract OCR 冒烟测试。

## 2. 输入用例与实际识别结果

所有成功转换都会在内容单元前写入 `<!-- loc:{...} -->` 定位锚点。表中“实际输出”来自 `test_markdown_conversion_matrix.py` 的断言与 Docker 实际运行，不是仅列预期。

### 2.1 成功识别与转换

| 编号 | 输入用例 | 实际识别输出 | 结果 |
| --- | --- | --- | --- |
| TC-MD-001 | `memo.log`：`第一段内容\n继续第一段\n\n第二段内容` | `format=text`、`mime=text/plain`、2 个 paragraph 单元；字符定位分别为 `0–10`、`13–17`；Markdown 含 2 个 `loc` 锚点 | 通过 |
| TC-MD-002 | `guide.md`：`# 审核规范\n\n- 核对付款期限\n- 核对验收条件` | `format=markdown`、`mime=text/markdown`、2 个段落单元；标题与列表标记完整保留 | 通过 |
| TC-MD-003 | HTML 含 `<h1>审核手册</h1><p>付款条款必须清晰。</p>`、CSS 和 `alert('hidden')` | `format=html`、2 个可见文本单元：`审核手册`、`付款条款必须清晰。`；HTML 标签、`script`、`style` 均未进入 Markdown | 通过 |
| TC-MD-004 | `config.json`：`{"name":"review","enabled":true}` | `format=json`、1 个 json 单元；实际输出缩进后的 `"name": "review"` 和 `"enabled": true` | 通过 |
| TC-MD-005a | `prices.csv`：表头 `项目,金额`，两行 `咨询,100`、`部署,200` | `format=delimited`、1 个 table 单元、3 行 2 列；实际生成表头、`| --- | --- |` 分隔行和两条数据行；`row_start=1,row_end=3` | 通过 |
| TC-MD-005b | `prices.tsv`：使用 Tab 分隔的 `项目/金额` 和 `咨询/100` | 识别为 2 行 2 列标准 Markdown 表格，包含表头分隔行；TSV 与 CSV 走同一表格结构 | 通过 |
| TC-MD-006 | 两页文本 PDF，正文分别为 `First page clause`、`Second page clause` | `format=pdf`、`pages=2`、2 个 page 单元，页码为 `[1,2]`；文本均进入 Markdown，`warnings=[]` | 通过 |
| TC-MD-007 | 一页无文本 PDF，OCR 适配器返回 `OCR recognized clause` | 进入 OCR 降级分支；输出 1 个 page 单元、`page=1`、正文 `OCR recognized clause`、警告 `第 1 页使用 OCR` | 通过 |
| TC-MD-010 | DOCX 含段落 `第一条 服务范围` 和 2×2 表格 `项目/金额/咨询/100` | `format=docx`、2 个单元；段落定位 `paragraph=1`，表格定位 `table=1`；表格实际含表头分隔行和 `咨询/100` 数据 | 通过 |
| TC-MD-011 | XLSX 含“报价”表（项目/金额，咨询/100）和“汇总”表（状态/通过） | `format=xlsx`、2 个 sheet 单元；输出 `### 报价`、`### 汇总` 和标准表格；定位工作表名分别为 `报价`、`汇总` | 通过 |
| TC-MD-012 | PPTX 两页，正文为 `项目汇报 1`、`风险说明 2` | `format=pptx`、2 个 slide 单元，幻灯片定位 `[1,2]`，两段文字均进入 Markdown | 通过 |
| TC-MD-013 | EML 含 From/To、`Subject: Contract review` 和正文 `Please review this contract.` | `format=eml`、2 个单元：`email_headers`、`email_body`；主题写入元数据，实际输出 `- subject: Contract review` 和邮件正文 | 通过 |
| TC-MD-014 | 32×18 PNG 图片，OCR 适配器返回 `图片中的付款条款` | `format=image`、`ocr=true`、1 个 ocr 单元；实际输出识别文字、`image_width=32`、`image_height=18` | 通过 |
| TC-MD-016 | ZIP 含 `合同.txt`（`第一条 保密义务`）、`metadata.json` 和 `payload.bin` | `format=zip`；实际提取前两个文件并生成 `## 合同.txt`、`## metadata.json`；定位 `entry=合同.txt`；二进制条目被跳过并写入 warnings | 通过 |
| TC-MD-021 | `source.txt`：`第一条 付款\n\n第二条 验收` | `format=text`、2 个 loc 锚点；转换前后源文件字节和内容完全一致 | 通过 |

### 2.2 失败关闭用例

失败用例的“通过”表示：解析器按预期拒绝并返回指定错误，没有生成空 Markdown。

| 编号 | 输入用例 | 实际识别结果/错误信息 | 结果 |
| --- | --- | --- | --- |
| TC-MD-008 | 一页无文本 PDF，OCR 返回空字符串 | `ParseError: PDF 没有可提取文字，OCR 未识别到内容` | 通过 |
| TC-MD-009 | pypdf 生成并密码加密的 PDF | `ParseError: 加密 PDF 无法解析，需要先移除密码` | 通过 |
| TC-MD-015 | 合法 PNG，OCR 引擎抛出 `tesseract unavailable` | `ParseError: 图片 OCR 不可用或识别失败：tesseract unavailable` | 通过 |
| TC-MD-017a | ZIP 条目名为 `../escape.txt` | `ParseError: 压缩包包含不安全路径` | 通过 |
| TC-MD-017b | ZIP 中央目录标记加密 | `ParseError: 不支持加密压缩包` | 通过 |
| TC-MD-017c | ZIP 中仅包含另一个 ZIP | `ParseError: 压缩包中没有可解析文件` | 通过 |
| TC-MD-018a | 空 TXT：`b""` | `ParseError: 文件为空` | 通过 |
| TC-MD-018b | 5 字节文本，设置 `max_bytes=4` | `ParseError: 文件超过允许大小` | 通过 |
| TC-MD-018c | 扩展名 PDF，内容 `not a pdf` | `ParseError: PDF 文件头无效` | 通过 |
| TC-MD-018d | 损坏 ZIP：`PK\x03\x04broken` | `ParseError: 损坏的压缩包` | 通过 |
| TC-MD-018e | 损坏 DOCX：`PK\x03\x04broken` | `ParseError: 损坏的 Office 压缩结构` | 通过 |
| TC-MD-018f | 旧版 `.doc` OLE 二进制头 | `ParseError: 无法可靠识别的二进制文件` | 通过 |
| TC-MD-018g | `.bin` 可执行文件头 `MZ\x00\x01` | `ParseError: 可执行二进制或无法安全解析的文件格式` | 通过 |
| TC-MD-019 | DOCM 风格 ZIP，含 `word/document.xml` 和 `word/vbaProject.bin` | `ParseError: 包含宏的 Office 文件已阻断` | 通过 |
| TC-MD-020 | `broken.json`：`{"missing": }` | `ParseError: JSON 格式无效：第 1 行` | 通过 |

### 2.3 Docker 真实 OCR 的输入与实际结果

测试脚本 `backend/scripts/ocr_smoke.py` 在 Docker 测试镜像中生成真实黑白图片，不再替换 OCR 引擎：

| 用例 | 输入 | 实际结果 |
| --- | --- | --- |
| OCR-DOCKER-001 | 1400×280 白底 PNG，DejaVu Sans 64 写入 `INVOICE 12345` | Tesseract 实际识别为 `INVOICE 12345`；`ocr=true`，测试通过 |
| OCR-DOCKER-002 | 将同一图片通过 Pillow 转为单页真实 PDF | PDF 识别出 `INVOICE` 和 `12345`；`pdf_pages=1`，`warnings=['第 1 页使用 OCR']`，测试通过 |

容器内实际输出：

```text
real OCR smoke passed: {
  'image_text': 'INVOICE 12345',
  'pdf_pages': 1,
  'pdf_warnings': ['第 1 页使用 OCR'],
  'tesseract_font': True
}
```

## 3. 关键输出样例

### PDF 页面

```markdown
<!-- loc:{"unit":1,"page":1} -->

First page clause
```

### DOCX / XLSX 表格

```markdown
| 项目 | 金额 |
| --- | --- |
| 咨询 | 100 |
```

XLSX 工作单元还包含工作表名：

```markdown
<!-- loc:{"unit":1,"sheet":"报价","row_start":1,"row_end":2} -->

### 报价

| 项目 | 金额 |
| --- | --- |
| 咨询 | 100 |
```

### 图片 OCR

```markdown
<!-- loc:{"unit":1,"image_width":32,"image_height":18} -->

图片中的付款条款
```

## 4. 测试发现并修正的问题

建立矩阵时发现以下转换缺陷，已修正并由最终测试覆盖：

1. Markdown 文件实际被标记为普通文本。现在返回 `format=markdown` 和 `text/markdown`。
2. DOCX 和 XLSX 表格只有管道符，没有 Markdown 表头分隔行。现在统一生成 `| --- | --- |`。
3. HTML 提取会包含 `script` 和 `style` 中的不可见内容。现在忽略这些节点。

## 5. 测试限制与待办

以下不属于当前转换器已实现的能力，因此本次报告不能视为对这些场景的通过认证：

- 除 Docker 中的真实 OCR 外，单元测试 OCR 分支通过受控替换适配器验证。Docker 测试镜像已用 Tesseract 5.5.0 真实识别英文 PNG 和扫描 PDF；中文语言包已安装，但中文图片识别准确率仍需扩充真实样本集评估。
- PDF 只验证文本页、空页 OCR 分支和加密拒绝；复杂多栏、扫描表格、水印与图片坐标尚未还原。
- DOCX/XLSX 目前覆盖普通段落、表格行和工作表；合并单元格、脚注、批注、公式、样式及嵌入对象未覆盖。
- PPTX 覆盖文本框与页码；组合形状、图表、备注页和图片文字未覆盖。
- HTML 只保留可见文字，不还原标题层级、列表、链接、表格和布局。
- ZIP 只展开一层安全归档；压缩炸弹的实际压缩比限制和更深层嵌套策略仍需加强。
- 旧版 DOC/XLS/PPT、加密 Office、签章 PDF、音视频及未知专有格式当前明确不支持。
- Markdown 文件中的复杂代码围栏若包含空行，仍可能被段落切分器拆开。
- 知识库当前仍是整份资料一个向量索引，本报告不验证父子分块，因为该能力尚未实现。
