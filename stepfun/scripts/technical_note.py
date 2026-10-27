"""Render the one-page submission note from measured results, never from estimates."""
import json
from pathlib import Path
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
from pypdf import PdfReader
ROOT=Path(__file__).resolve().parents[1]
d=json.loads((ROOT/'artifacts/performance-summary.json').read_text())
pdfmetrics.registerFont(TTFont('CJK','/System/Library/Fonts/Supplemental/Arial Unicode.ttf'))
navy=colors.HexColor('#18314f');blue=colors.HexColor('#2458db');muted=colors.HexColor('#51647c')
body=ParagraphStyle('Body',fontName='CJK',fontSize=9,leading=14,wordWrap='CJK',textColor=navy,spaceAfter=5)
small=ParagraphStyle('Small',parent=body,fontSize=7.4,leading=11,textColor=muted)
head=ParagraphStyle('Heading',parent=body,fontSize=11,leading=16,textColor=blue,spaceBefore=9,spaceAfter=5)
title=ParagraphStyle('Title',parent=body,fontSize=24,leading=30,spaceAfter=5)
output=ROOT/'output/pdf/stepfun-technical-note.pdf';output.parent.mkdir(parents=True,exist_ok=True)
story=[]
def p(text,style=body):story.append(Paragraph(text,style))
def table(rows,widths):
 t=Table(rows,colWidths=widths,hAlign='LEFT')
 t.setStyle(TableStyle([('FONTNAME',(0,0),(-1,-1),'CJK'),('FONTSIZE',(0,0),(-1,-1),8),('LEADING',(0,0),(-1,-1),12),('TEXTCOLOR',(0,0),(-1,0),navy),('BACKGROUND',(0,0),(-1,0),colors.HexColor('#eaf0fb')),('BOTTOMPADDING',(0,0),(-1,-1),6),('TOPPADDING',(0,0),(-1,-1),6),('LINEBELOW',(0,0),(-1,0),.6,colors.HexColor('#b7c9e4')),('LINEBELOW',(0,1),(-1,-1),.3,colors.HexColor('#dde5ef')),('VALIGN',(0,0),(-1,-1),'MIDDLE')]))
 story.append(t)
p('Local Lens · 本地知镜',title)
p('StepFun / OceanBase 2026  |  浏览器本地知识库  |  2026-10-27',small)
p('端侧运行与数据库检索',head)
p('浏览器 Worker 使用 Transformers.js 3.8.1 执行文档及查询 embedding，512 维、CLS 池化、L2 归一化；查询使用 BGE 中文检索指令。优先 WebGPU / FP16，缺少能力或初始化失败自动使用 WASM / INT8。Node 不执行推理；模型和运行时资产均由本机提供。')
p('seekdb-js 1.4.0 连接独立 seekdb 1.4.0：每个知识库含 HNSW 余弦索引和 ngram 全文索引，通过 DBMS_HYBRID_SEARCH 在数据库完成 RRF 融合。浏览器及 Node 均不拼接两路排名。')
p('模型来源、精度与实际体积',head)
p('Xenova/bge-small-zh-v1.5；固定 revision 75c43b069aac4d136ba6bc1122f995fedcfd2781。使用上游公开 FP32、FP16、INT8 ONNX 文件，不声称自行量化；模型文件与上游 LFS SHA-256 一致。',small)
rows=[['精度','ONNX / MiB','模型资产合计 / MiB','压缩比']]
for v in d['modelPayloads']:rows.append([v['name'],f"{v['weights']/1048576:.2f}",f"{v['total']/1048576:.2f}",f"{v['compressionRatio']:.3f}x"])
table(rows,[100,130,165,126])
p('统一口径：ONNX + 同一组 tokenizer/config，不含运行时。压缩比 = FP32 资产字节数 / 对应精度资产字节数。模型与固定版本下载方法见 model-manifest.json。',small)
p('同机性能与检索质量实测',head)
p('Mac17,2 / arm64 / 32 GiB / 10 核；macOS 27.0.1；Chrome 156.0.8078.47。24 篇文本、12 条标注查询，每配置预热后三轮；吞吐和延迟为中位数，质量为查询均值。',small)
rows=[['配置','文档 / 秒','seekdb / ms','预热查询 / ms','R@5 / nDCG@5']]
for s in d['summaries']:
 name=f"{s['dtype'].upper().replace('Q8','INT8')} / {s['backend'].upper()} / B{s['batchSize']}"
 rows.append([name,f"{s['documentsPerSecond']:.1f}",f"{s['searchMs']:.1f}",f"{s['endToEndMs']:.1f}",f"{s['recallAt5']:.3f} / {s['ndcgAt5']:.3f}"])
table(rows,[177,75,75,80,114])
g=d['comparisons']['fp16VsFp32SameGpuThroughputChangePercent'];b=d['comparisons']['wasmBatch8Vs1ThroughputChangePercent'];q=d['comparisons']['fp16VsFp32SameGpuEndToEndChangePercent']
p(f'同 WebGPU、同 batch 8 下，FP16 吞吐相对 FP32 变化 {g:+.1f}%。WASM INT8 的 batch 8 相对 batch 1 变化 {b:+.1f}%；生产默认 WASM batch 1、WebGPU batch 8。FP16 单查询端到端延迟变化 {q:+.1f}%（正值为变慢）；全部配置检索质量在本开发集上相同。',small)
startup=[s['startupQuery']['endToEndMs'] for s in d['summaries']]
p(f'资源响应体传输、模型加载、首次推理、新 Worker 首次查询与预热查询分别记录；首次查询包含模型准备，Chrome 五配置为 {min(startup):.1f}-{max(startup):.1f} ms。本地读取不等于互联网冷下载；原始结果及退化均保留，本开发集不能代表通用质量。',small)
p('状态一致性、验收与复现',head)
p('稳定分块 ID 支持增量、去重、同名更新；索引刷新后实际查询确认可见。切换或更新知识库会清除旧结果。Chrome 156.0.8078.47 与 Edge 156.0.4314.50 各完成五配置三轮；Edge 诊断页确认 WebGPU Disabled 后，自动 WASM 完成导入和检索并完成三配置三轮。另通过 HTTP 503 初始化失败降级验收。',small)
p('复现：npm ci → npm run models → npm run db:up → npm run build → npm start；打开 127.0.0.1:8790。8 项单元、11 项真实数据库检查通过；独立目录依赖安装、测试、构建通过。真实 TXT 上传、切换回归及重启恢复证据见 artifacts/，逐项验收见 ACCEPTANCE.md；源码、数据、模型获取及索引配置均在 stepfun/。',small)
p('模型：https://huggingface.co/Xenova/bge-small-zh-v1.5  |  详细说明：README.md',small)
def footer(canvas,doc):
 canvas.setStrokeColor(colors.HexColor('#dce4ee'));canvas.line(36,32,A4[0]-36,32)
 canvas.setFont('CJK',7);canvas.setFillColor(muted);canvas.drawString(36,21,'Local Lens  |  本地验收记录不代替正式平台成绩');canvas.drawRightString(A4[0]-36,21,'1 / 1')
SimpleDocTemplate(str(output),pagesize=A4,rightMargin=36,leftMargin=36,topMargin=28,bottomMargin=42).build(story,onFirstPage=footer,onLaterPages=footer)
assert len(PdfReader(output).pages)==1,'Technical note must be exactly one page'
print(output)
