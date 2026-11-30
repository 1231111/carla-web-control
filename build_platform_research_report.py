from __future__ import annotations

from datetime import date
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor


OUTPUT_DOCX = Path(r"D:\AI-STAR v1\carla-web-control\自动驾驶AI在环测试平台虚拟仿真平台选型调研报告.docx")
TENDER_DOCX = Path(r"C:\Users\abc\Desktop\AI-STAR v1\工具技术文档\3-自动驾驶人工智能在环测试平台技术要求.docx")

BLUE = RGBColor(46, 116, 181)
DARK_BLUE = RGBColor(31, 77, 120)
INK = RGBColor(11, 37, 69)
GRAY = RGBColor(95, 95, 95)
LIGHT_GRAY = "F2F4F7"
BLUE_GRAY = "E8EEF5"
CALLOUT = "F4F6F9"
RISK_FILL = "FCE4D6"
GOOD_FILL = "E2F0D9"
WARN_FILL = "FFF2CC"
WHITE = "FFFFFF"


def set_run_font(run, size: float | None = None, bold: bool | None = None, color: RGBColor | None = None,
                 east_asia: str = "微软雅黑", latin: str = "Calibri") -> None:
    run.font.name = latin
    run._element.rPr.rFonts.set(qn("w:ascii"), latin)
    run._element.rPr.rFonts.set(qn("w:hAnsi"), latin)
    run._element.rPr.rFonts.set(qn("w:eastAsia"), east_asia)
    if size is not None:
        run.font.size = Pt(size)
    if bold is not None:
        run.bold = bold
    if color is not None:
        run.font.color.rgb = color


def set_paragraph_spacing(paragraph, before: float = 0, after: float = 6, line: float = 1.1) -> None:
    paragraph.paragraph_format.space_before = Pt(before)
    paragraph.paragraph_format.space_after = Pt(after)
    paragraph.paragraph_format.line_spacing = line


def add_paragraph(doc: Document, text: str = "", size: float = 11, bold: bool = False,
                  color: RGBColor | None = None, after: float = 6, before: float = 0,
                  align: WD_ALIGN_PARAGRAPH | None = None) -> None:
    p = doc.add_paragraph()
    set_paragraph_spacing(p, before=before, after=after)
    if align is not None:
        p.alignment = align
    if text:
        r = p.add_run(text)
        set_run_font(r, size=size, bold=bold, color=color)


def add_bullets(doc: Document, items: list[str], level: int = 0) -> None:
    for item in items:
        p = doc.add_paragraph(style="List Bullet" if level == 0 else "List Bullet 2")
        set_paragraph_spacing(p, after=4, line=1.167)
        p.paragraph_format.left_indent = Inches(0.5 + level * 0.25)
        p.paragraph_format.first_line_indent = Inches(-0.25)
        r = p.add_run(item)
        set_run_font(r, size=10.6)


def add_numbered(doc: Document, items: list[str]) -> None:
    for item in items:
        p = doc.add_paragraph(style="List Number")
        set_paragraph_spacing(p, after=4, line=1.167)
        p.paragraph_format.left_indent = Inches(0.5)
        p.paragraph_format.first_line_indent = Inches(-0.25)
        r = p.add_run(item)
        set_run_font(r, size=10.6)


def shade_cell(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = tc_pr.find(qn("w:shd"))
    if shd is None:
        shd = OxmlElement("w:shd")
        tc_pr.append(shd)
    shd.set(qn("w:fill"), fill)


def set_cell_margins(cell, top: int = 80, bottom: int = 80, start: int = 120, end: int = 120) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_mar = tc_pr.find(qn("w:tcMar"))
    if tc_mar is None:
        tc_mar = OxmlElement("w:tcMar")
        tc_pr.append(tc_mar)
    for name, value in [("top", top), ("bottom", bottom), ("start", start), ("end", end)]:
        node = tc_mar.find(qn(f"w:{name}"))
        if node is None:
            node = OxmlElement(f"w:{name}")
            tc_mar.append(node)
        node.set(qn("w:w"), str(value))
        node.set(qn("w:type"), "dxa")


def set_cell_text(cell, text: str, bold: bool = False, size: float = 9.2,
                  color: RGBColor | None = None, align: WD_ALIGN_PARAGRAPH | None = None) -> None:
    cell.text = ""
    p = cell.paragraphs[0]
    set_paragraph_spacing(p, after=0, line=1.05)
    if align is not None:
        p.alignment = align
    r = p.add_run(text)
    set_run_font(r, size=size, bold=bold, color=color)
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    set_cell_margins(cell)


def set_table_geometry(table, widths_dxa: list[int], indent_dxa: int = 120) -> None:
    tbl = table._tbl
    tbl_pr = tbl.tblPr
    tbl_w = tbl_pr.find(qn("w:tblW"))
    if tbl_w is None:
        tbl_w = OxmlElement("w:tblW")
        tbl_pr.append(tbl_w)
    tbl_w.set(qn("w:w"), str(sum(widths_dxa)))
    tbl_w.set(qn("w:type"), "dxa")

    tbl_ind = tbl_pr.find(qn("w:tblInd"))
    if tbl_ind is None:
        tbl_ind = OxmlElement("w:tblInd")
        tbl_pr.append(tbl_ind)
    tbl_ind.set(qn("w:w"), str(indent_dxa))
    tbl_ind.set(qn("w:type"), "dxa")

    tbl_layout = tbl_pr.find(qn("w:tblLayout"))
    if tbl_layout is None:
        tbl_layout = OxmlElement("w:tblLayout")
        tbl_pr.append(tbl_layout)
    tbl_layout.set(qn("w:type"), "fixed")

    grid = tbl.find(qn("w:tblGrid"))
    if grid is None:
        grid = OxmlElement("w:tblGrid")
        tbl.insert(0, grid)
    for child in list(grid):
        grid.remove(child)
    for width in widths_dxa:
        col = OxmlElement("w:gridCol")
        col.set(qn("w:w"), str(width))
        grid.append(col)

    for row in table.rows:
        for idx, cell in enumerate(row.cells):
            tc_pr = cell._tc.get_or_add_tcPr()
            tc_w = tc_pr.find(qn("w:tcW"))
            if tc_w is None:
                tc_w = OxmlElement("w:tcW")
                tc_pr.append(tc_w)
            tc_w.set(qn("w:w"), str(widths_dxa[min(idx, len(widths_dxa) - 1)]))
            tc_w.set(qn("w:type"), "dxa")


def add_table(doc: Document, headers: list[str], rows: list[list[str]], widths_dxa: list[int],
              header_fill: str = LIGHT_GRAY, font_size: float = 9.0) -> None:
    table = doc.add_table(rows=1, cols=len(headers))
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    table.style = "Table Grid"
    set_table_geometry(table, widths_dxa)
    header_cells = table.rows[0].cells
    for idx, header in enumerate(headers):
        shade_cell(header_cells[idx], header_fill)
        set_cell_text(header_cells[idx], header, bold=True, size=font_size, color=INK, align=WD_ALIGN_PARAGRAPH.CENTER)
    for row in rows:
        cells = table.add_row().cells
        for idx, value in enumerate(row):
            set_cell_text(cells[idx], value, size=font_size)
    doc.add_paragraph().paragraph_format.space_after = Pt(4)


def add_callout(doc: Document, title: str, lines: list[str], fill: str = CALLOUT) -> None:
    table = doc.add_table(rows=1, cols=1)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.LEFT
    set_table_geometry(table, [9360])
    cell = table.cell(0, 0)
    shade_cell(cell, fill)
    set_cell_margins(cell, top=120, bottom=120, start=160, end=160)
    cell.text = ""
    p = cell.paragraphs[0]
    set_paragraph_spacing(p, after=4, line=1.1)
    r = p.add_run(title)
    set_run_font(r, size=11, bold=True, color=INK)
    for line in lines:
        p2 = cell.add_paragraph()
        set_paragraph_spacing(p2, after=2, line=1.1)
        r2 = p2.add_run(line)
        set_run_font(r2, size=10.5)
    doc.add_paragraph().paragraph_format.space_after = Pt(4)


def configure_styles(doc: Document) -> None:
    section = doc.sections[0]
    section.page_width = Inches(8.5)
    section.page_height = Inches(11)
    section.top_margin = Inches(1)
    section.bottom_margin = Inches(1)
    section.left_margin = Inches(1)
    section.right_margin = Inches(1)
    section.header_distance = Inches(0.492)
    section.footer_distance = Inches(0.492)

    styles = doc.styles
    normal = styles["Normal"]
    normal.font.name = "Calibri"
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
    normal.font.size = Pt(11)
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.1

    for style_name, size, color, before, after in [
        ("Heading 1", 16, BLUE, 16, 8),
        ("Heading 2", 13, BLUE, 12, 6),
        ("Heading 3", 12, DARK_BLUE, 8, 4),
    ]:
        style = styles[style_name]
        style.font.name = "Calibri"
        style._element.rPr.rFonts.set(qn("w:eastAsia"), "微软雅黑")
        style.font.size = Pt(size)
        style.font.bold = True
        style.font.color.rgb = color
        style.paragraph_format.space_before = Pt(before)
        style.paragraph_format.space_after = Pt(after)
        style.paragraph_format.line_spacing = 1.1

    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    set_paragraph_spacing(footer, after=0)
    run = footer.add_run("自动驾驶AI在环测试平台虚拟仿真平台选型调研报告")
    set_run_font(run, size=9, color=GRAY)


def add_cover(doc: Document) -> None:
    add_paragraph(doc, "技术调研报告", size=11, bold=True, color=GRAY, after=14)
    p = doc.add_paragraph()
    set_paragraph_spacing(p, after=6)
    r = p.add_run("自动驾驶AI在环测试平台\n虚拟仿真平台选型调研报告")
    set_run_font(r, size=24, bold=True, color=INK)
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT

    add_paragraph(
        doc,
        "对比对象：TAD Sim、CARLA、MathWorks RoadRunner、NVIDIA DRIVE Sim、dSPACE AURELION、IPG CarMaker、VTD 等",
        size=12,
        color=GRAY,
        after=20,
    )
    add_callout(
        doc,
        "报告用途",
        [
            "面向《自动驾驶人工智能在环测试平台技术要求》进行平台选型、二次开发路线和投标交付可行性判断。",
            "重点关注：高保真3D虚拟环境、可视化场景编辑、AI闭环接入、传感器仿真、故障注入、任务执行与报告生成。",
        ],
        fill=BLUE_GRAY,
    )
    add_table(
        doc,
        ["项目", "内容"],
        [
            ["依据文件", str(TENDER_DOCX)],
            ["形成日期", str(date.today())],
            ["建议结论", "短期采用 CARLA + 自研Web平台快速形成可演示闭环；中期引入 RoadRunner/OpenX 资产链；长期按HIL/传感器精度评估商业平台。"],
        ],
        [1700, 7660],
        font_size=9.5,
    )
    doc.add_page_break()


def add_requirement_section(doc: Document) -> None:
    doc.add_heading("一、招标文件需求拆解", level=1)
    add_paragraph(
        doc,
        "招标文件不是单纯要求一个3D展示页面，而是要求面向车载智能设备、感知AI、决策规划AI和闭环控制的虚拟仿真测试平台。"
        "平台需要支持从场景构建、算法接入、仿真运行、传感器输出、故障注入到结果报告的完整测试链路。",
    )
    add_table(
        doc,
        ["需求域", "招标关注点", "对平台选型的含义"],
        [
            ["虚拟仿真环境", "道路、交通参与者、环境天气、车辆动力学、摄像头/激光雷达/毫米波雷达/超声波传感器。", "仿真引擎必须有真实道路、车辆、行人、交通信号和传感器数据输出，不只是Three.js可视化。"],
            ["场景管理", "可视化编辑器、拖拽添加道路/交通参与者/环境要素、模板复用、OpenSCENARIO/OpenDRIVE导入。", "需要场景资产库、坐标转换、参数化场景、标准格式导入导出能力。"],
            ["AI算法接入", "离线/在线接入，支持C/C++、Python、TCP/IP、UDP、ROS，支持容器化。", "必须提供算法适配层和运行沙箱，不能把AI逻辑写死在前端。"],
            ["闭环控制", "传感器数据实时输入AI，AI输出控制指令驱动车辆，记录速度、轨迹、控制量。", "需要稳定的仿真时钟、低延迟通信和可复现实验任务。"],
            ["鲁棒性/泛化", "传感器噪声、遮挡、眩光、丢帧、恶劣天气、异常输入、陌生路况。", "传感器和环境参数必须可编排，支持故障注入与批量测试。"],
            ["任务与报告", "任务管理、批量执行、失败重试、日志、指标统计、可视化报告。", "需要后端任务队列、数据落库、指标计算和报告生成模块。"],
            ["系统管理", "权限、数据加密、备份恢复、稳定运行。", "投标交付阶段可作为平台管理能力规划，原型阶段可先实现基础用户和审计。"],
        ],
        [1450, 3800, 4110],
        font_size=8.4,
    )
    add_callout(
        doc,
        "核心判断",
        [
            "若目标是投标演示和二次开发落地，CARLA具备最高的开源可控性；若目标是车规级HIL和高精度传感器验证，商业平台仍需要评估。",
            "Three.js适合做Web端场景编辑器、资产预览和轻量数字孪生，不适合作为唯一的自动驾驶物理仿真内核。",
        ],
        fill=GOOD_FILL,
    )


def add_scoring_section(doc: Document) -> None:
    doc.add_heading("二、平台契合度总览", level=1)
    add_paragraph(
        doc,
        "评分采用5分制：5表示高度契合或能力成熟，3表示可用但需要明显集成/二开，1表示能力弱或主要依赖外部系统。"
        "评分偏向招标交付可落地性，而不是单项技术宣传强弱。",
    )
    add_table(
        doc,
        ["平台", "总体契合度", "高保真仿真", "场景编辑/OpenX", "AI闭环", "传感器仿真", "Web二开", "综合结论"],
        [
            ["TAD Sim", "4.0", "4", "4", "4", "4", "3", "国产自动驾驶仿真方向契合度高，但需确认商业授权、SDK开放度和二开边界。"],
            ["CARLA", "4.1", "4", "3", "5", "4", "5", "最适合快速自研和投标原型；需补场景编辑器、资产库、任务报告和工程稳定性。"],
            ["RoadRunner", "3.7", "3", "5", "3", "3", "3", "强在道路/场景/OpenX资产生产；通常作为场景工具链，不单独承担闭环仿真内核。"],
            ["NVIDIA DRIVE Sim", "4.0", "5", "4", "4", "5", "2", "感知和传感器高保真强，生态先进；授权、硬件、集成门槛较高。"],
            ["dSPACE AURELION", "4.0", "5", "3", "4", "5", "2", "传感器真实仿真和SIL/HIL强，适合车规验证；平台封闭且成本高。"],
            ["IPG CarMaker", "4.1", "4", "4", "4", "5", "2", "车辆动力学、ADAS、MIL/SIL/HIL/VIL成熟；Web化和深度定制受商业接口约束。"],
            ["VTD", "3.9", "4", "4", "4", "4", "2", "传统ADAS/自动驾驶仿真能力完整，OpenX生态好；采购和二开门槛高。"],
            ["Three.js自研", "2.4", "3", "4", "2", "1", "5", "适合编辑器和展示层，不建议单独承担物理、传感器、交通流与闭环仿真。"],
        ],
        [1200, 820, 820, 1000, 760, 900, 820, 3040],
        font_size=7.8,
    )
    add_callout(
        doc,
        "推荐组合",
        [
            "近期：CARLA作为仿真内核，自研Web控制台作为交付界面，Python/FastAPI/WebSocket作为平台服务层。",
            "中期：引入RoadRunner或OpenX工具链补齐道路和场景资产生产，实现拖拽布置、参数化生成和OpenSCENARIO导出。",
            "远期：面向车规/硬件在环验证，按预算评估dSPACE AURELION、IPG CarMaker、VTD或NVIDIA DRIVE Sim。",
        ],
        fill=BLUE_GRAY,
    )


def add_platform_analysis(doc: Document) -> None:
    doc.add_heading("三、重点平台分析", level=1)

    platforms = [
        (
            "TAD Sim",
            "腾讯自动驾驶仿真系统，定位于自动驾驶系统研发和验证，强调跨平台、分布式、闭环仿真、三维重建、交通流和工业级车辆动力学。",
            [
                "与招标文件中的“虚拟仿真环境 + AI算法接入 + 闭环控制 + 场景管理”目标较接近。",
                "国产化和本地生态沟通成本相对低，适合采购侧认可国产方案的场景。",
                "从公开资料看，闭环感知/决策/控制验证是其核心叙事。",
            ],
            [
                "公开社区、教程和可检索问题解决资料弱于CARLA。",
                "商业版能力、源码开放程度、Web二开接口、模型导入能力需要厂商确认。",
                "若作为核心投标方案，需要尽早完成POC和授权边界确认。",
            ],
            "C++/Python/脚本接口能力需以实际SDK为准；二开难度主要取决于授权、接口文档、可部署形态和资产管线开放程度。",
        ),
        (
            "CARLA",
            "开源自动驾驶仿真平台，基于Unreal生态，提供Python API、车辆/行人/传感器/交通标志等Actor模型，适合快速构建闭环仿真原型。",
            [
                "开源可控，Python SDK成熟，适合快速接入Web后端和AI算法。",
                "支持车辆、行人、传感器、天气、地图、交通管理等核心对象，能满足投标演示的主链路。",
                "适合自研拖拽式场景编辑器、任务队列、报告系统、AI闭环适配层。",
            ],
            [
                "原生编辑器和资产管理不是面向业务人员的Web拖拽体验，需要二开。",
                "真实车型、行人、交通标志、复杂道路资产需要补充或转换导入。",
                "高精度雷达/激光雷达物理建模、HIL实时性、长期稳定运行需要工程化加固。",
            ],
            "核心二开语言为Python；深度传感器、地图、Unreal资产和引擎层扩展涉及C++/Unreal。Web端建议Vue/React + Three.js编辑器，后端FastAPI/WebSocket。",
        ),
        (
            "MathWorks RoadRunner / RoadRunner Scenario",
            "RoadRunner偏向道路、场景和OpenX资产生产，RoadRunner Scenario可构建自动驾驶测试场景并导出OpenSCENARIO/OpenDRIVE等格式。",
            [
                "非常适合补齐招标中的可视化场景编辑、道路构建、场景复用、OpenX导入导出。",
                "可与CARLA、esmini、dSPACE、IPG等形成“场景生产 + 仿真执行”链路。",
                "工具成熟，适合工程人员生产标准化测试资产。",
            ],
            [
                "不是完整替代CARLA/TAD Sim的仿真运行内核。",
                "授权成本和与自研Web平台的集成方式需要评估。",
                "如果业务用户必须全部在Web内拖拽，仍需自研Web编辑器或封装工作流。",
            ],
            "主要围绕MATLAB/Simulink/RoadRunner工具链；二开重点是文件交换、场景模板生成、OpenX标准一致性校验。",
        ),
        (
            "NVIDIA DRIVE Sim / Omniverse生态",
            "面向自动驾驶高保真仿真、合成数据、场景重建和大规模验证，强调Omniverse、传感器真实感和AI生成/重建能力。",
            [
                "视觉高保真和传感器数据生成能力强，适合感知算法验证和合成数据。",
                "与NVIDIA GPU、Omniverse、生成式AI生态协同好。",
                "适合长期建设高保真仿真云平台或大规模数据闭环。",
            ],
            [
                "部署、授权、硬件和工程门槛高。",
                "与国内投标场景中的Web定制化、拖拽编辑、私有化二开需要专门评估。",
                "相比CARLA，快速形成可控原型的成本更高。",
            ],
            "主要涉及Python、C++、USD/Omniverse Kit、NVIDIA GPU生态；二开难点集中在平台授权、资产管线、传感器配置和云端算力。",
        ),
        (
            "dSPACE AURELION",
            "dSPACE传感器真实仿真方案，强调摄像头、雷达、激光雷达、超声波等传感器模型，以及SIL/HIL/cloud验证。",
            [
                "非常契合招标中的传感器高保真、故障注入、鲁棒性测试和软硬协同验证。",
                "车规验证和硬件在环能力强，适合正式验证实验室。",
                "对感知设备厂商的传感器真实性要求更有支撑。",
            ],
            [
                "商业闭源，采购成本和交付周期较高。",
                "自研Web控制台深度接管其仿真世界的自由度有限。",
                "不适合作为低成本快速原型首选。",
            ],
            "以商业工具链和接口集成为主；二开难点不是语言本身，而是授权、实时接口、HIL设备、传感器模型参数和数据闭环。",
        ),
        (
            "IPG CarMaker",
            "成熟虚拟试车平台，覆盖MIL/SIL/HIL/VIL，车辆动力学、道路、交通、传感器模型和自动化测试能力完整。",
            [
                "车辆动力学、ADAS功能验证、HIL/VIL能力强，适合车载设备实车前验证。",
                "任务自动化、批量测试和传感器模型比开源平台更成熟。",
                "适合严肃工程验证和认证前测试流程。",
            ],
            [
                "商业授权成本高，Web二开和深度定制受接口约束。",
                "面向投标演示时，前期集成周期可能长于CARLA。",
                "需要专业工程师维护测试模型和工具链。",
            ],
            "通常结合C/C++、MATLAB/Simulink、Python/API和HIL接口；二开重点是测试自动化、模型接口和结果评价。",
        ),
        (
            "VTD / VTDx",
            "传统ADAS/自动驾驶虚拟测试环境，OpenDRIVE/OpenSCENARIO生态基础好，支持复杂环境、传感器、车辆和行人建模。",
            [
                "OpenX标准和交通场景能力成熟，适合场景库和自动化验证。",
                "传感器、车辆、交通参与者能力较完整。",
                "适合大型企业级仿真平台路线。",
            ],
            [
                "采购、部署和二开门槛较高。",
                "Web化交付需要额外平台层封装。",
                "国内交付支持、版本授权和生态适配需要单独评估。",
            ],
            "以商业接口、C++/Python/插件和OpenX文件链路为主；二开难点集中在接口授权、实时数据通道和工具链适配。",
        ),
    ]

    for name, overview, strengths, weaknesses, dev in platforms:
        doc.add_heading(name, level=2)
        add_paragraph(doc, overview)
        add_table(
            doc,
            ["维度", "分析"],
            [
                ["优势", "；".join(strengths)],
                ["不足/风险", "；".join(weaknesses)],
                ["语言与二开", dev],
            ],
            [1500, 7860],
            font_size=8.8,
        )


def add_fit_and_difficulty(doc: Document) -> None:
    doc.add_heading("四、二次开发难点与技术栈对比", level=1)
    add_table(
        doc,
        ["平台", "主要开发语言/接口", "二开难点", "适合承担的角色", "不建议承担的角色"],
        [
            ["TAD Sim", "以实际SDK为准，通常涉及C++/Python/仿真接口/OpenX。", "公开资料少；授权和SDK开放度需确认；Web集成边界不确定。", "国产化仿真内核、商业交付候选。", "在未完成POC前作为唯一承诺方案。"],
            ["CARLA", "Python API、Unreal/C++、OpenDRIVE、ROS桥接、传感器数据流。", "资产导入、真实传感器、性能、稳定性、场景编辑器需要自研。", "开源仿真内核、Web平台原型、AI闭环。", "车规级高精度传感器/HIL唯一依据。"],
            ["RoadRunner", "MATLAB/Simulink、OpenDRIVE、OpenSCENARIO、FBX。", "授权成本；Web化需封装；运行闭环能力依赖外部仿真器。", "道路/场景/OpenX资产生产。", "单独作为仿真运行内核。"],
            ["DRIVE Sim", "Python、C++、USD、Omniverse Kit、GPU生态。", "硬件、授权、云端管线、学习成本高。", "高保真感知、合成数据、场景重建。", "低成本快速投标原型。"],
            ["dSPACE AURELION", "商业接口、HIL/SIL接口、传感器模型配置。", "授权和硬件生态绑定；深度Web二开难。", "车规传感器验证、HIL。", "完全自研可控平台内核。"],
            ["IPG CarMaker", "C/C++、MATLAB/Simulink、Python/API、HIL接口。", "商业工具链复杂；接口和License约束。", "车辆动力学、ADAS测试、HIL/VIL。", "轻量Web编辑原型。"],
            ["Three.js", "TypeScript/JavaScript、WebGL/WebGPU、glTF。", "物理真实度、传感器模型、交通流、车辆动力学都需自研。", "Web场景编辑器、模型库预览、拖拽交互、结果可视化。", "替代CARLA/TAD Sim作为唯一仿真内核。"],
        ],
        [1180, 1900, 2350, 2000, 1930],
        font_size=7.9,
    )

    doc.add_heading("与招标功能的匹配矩阵", level=2)
    add_table(
        doc,
        ["招标功能", "CARLA", "TAD Sim", "RoadRunner", "商业HIL平台", "自研Web/Three.js"],
        [
            ["高保真3D道路与交通参与者", "可实现，资产需补", "较契合", "适合生产道路/场景", "成熟", "只适合展示/编辑"],
            ["摄像头/雷达/激光雷达/超声波仿真", "基础可用，真实度需增强", "需POC确认", "非核心", "强", "不适合"],
            ["AI在线闭环控制", "强，Python/ROS友好", "较契合", "依赖外部仿真", "强但集成复杂", "作为控制台"],
            ["拖拽式场景编辑", "需自研", "需确认", "强", "通常有工具", "强"],
            ["OpenSCENARIO/OpenDRIVE", "可接入/扩展", "需确认版本", "强", "强", "可做导入导出界面"],
            ["任务批量执行/失败重试/报告", "需平台层自研", "需平台层集成", "非核心", "通常较成熟", "适合做平台层"],
            ["模型上传：行人/车辆/障碍物", "可通过Unreal/资产管线实现", "需确认", "可作为资产生产", "受工具链约束", "适合预览和管理"],
        ],
        [1950, 1480, 1480, 1680, 1650, 1120],
        font_size=7.8,
    )


def add_current_project_gap(doc: Document) -> None:
    doc.add_heading("五、当前CARLA Web原型差距清单", level=1)
    add_paragraph(
        doc,
        "结合当前项目方向，CARLA + Web方案可以作为投标原型和持续二开基础，但必须明确它距离招标完整交付还有若干工程缺口。"
    )
    add_table(
        doc,
        ["差距项", "当前常见问题", "建议补齐方式", "优先级"],
        [
            ["真实模型拖拽布置", "前端若只显示点、方框或标签，无法满足“真实仿真实体”的观感和业务需求。", "建立模型库：车辆、行人、非机动车、障碍物、红绿灯、交通标志；前端使用Three.js/glTF预览，后端映射到CARLA blueprint或Unreal资产。", "P0"],
            ["摄像机视角", "相机未对准被测车辆前方道路，用户无法像实车测试一样布置前方50/100m目标。", "默认绑定ego车前视角；提供俯视编辑视角和车头前方执行视角切换。", "P0"],
            ["道路场景编辑", "仅切地图或生成预设场景不等于可视化场景编辑。", "引入地图道路坐标拾取、沿车道纵向距离布置、OpenDRIVE坐标换算和拖拽吸附。", "P0"],
            ["AI闭环接入", "如果只有手动控制和摄像头流，不能覆盖AI算法接入测评。", "增加算法适配器：HTTP/gRPC/TCP/UDP/ROS；统一传感器帧、控制指令、延迟统计。", "P1"],
            ["传感器故障注入", "仅调分辨率/帧率不足以支撑鲁棒性测试。", "加入遮挡、噪声、模糊、丢帧、眩光、点云缺失、天气扰动等可编排参数。", "P1"],
            ["任务与报告", "页面操作没有形成可复现任务和结果报告。", "建立任务队列、场景快照、指标计算、失败重试、日志和报告导出。", "P1"],
            ["性能与延迟", "MJPEG视频流容易卡顿且延迟高。", "短期控制分辨率/帧率/编码；中期H.264/WebRTC或RTSP；状态数据走WebSocket。", "P1"],
            ["资产导入", "用户希望上传行人/障碍物模型，CARLA并非网页上传后即可直接变成仿真Actor。", "Web上传后进入资产审核/转换管线，转换为Unreal可用资产或前端展示资产，并建立仿真替身映射。", "P2"],
        ],
        [1300, 2500, 4300, 1260],
        font_size=8.0,
    )


def add_recommendation(doc: Document) -> None:
    doc.add_heading("六、推荐技术路线", level=1)
    add_callout(
        doc,
        "推荐结论",
        [
            "首选路线：CARLA + 自研Web平台 + Three.js场景编辑器 + Python后端 + WebSocket实时状态 + OpenX场景标准。",
            "补强路线：引入RoadRunner或兼容OpenSCENARIO/OpenDRIVE的场景工具，解决道路和复杂场景资产生产效率。",
            "验证路线：如招标方强调车规级传感器/HIL，则并行评估dSPACE AURELION、IPG CarMaker或VTD作为商业增强。",
        ],
        fill=GOOD_FILL,
    )
    doc.add_heading("建议系统架构", level=2)
    add_table(
        doc,
        ["层级", "建议组成", "职责"],
        [
            ["前端交互层", "Vue/React + Three.js + glTF模型库 + 悬浮面板/下拉控件/拖拽编辑。", "地图选择、车头前方道路视角、模型拖拽、实体参数配置、任务执行、结果查看。"],
            ["平台服务层", "FastAPI + WebSocket + 任务队列 + 场景管理 + 数据库。", "一次性命令、实时状态同步、任务排队、日志、报告、权限和数据管理。"],
            ["仿真适配层", "CARLA Python SDK + OpenSCENARIO/OpenDRIVE解析 + Blueprint/资产映射。", "地图切换、Actor生成、传感器配置、交通管理、天气和故障注入。"],
            ["AI接入层", "HTTP/gRPC/TCP/UDP/ROS/容器适配器。", "接收传感器数据，调用AI算法，返回方向/油门/制动或感知结果。"],
            ["评测分析层", "指标计算、延迟统计、召回率/误检率/漏检率、轨迹偏差、碰撞/违规事件。", "生成测试结果、报告和数据闭环。"],
            ["资产工具链", "RoadRunner/OpenX工具、Unreal资产转换、模型审核、版本管理。", "生产道路、车辆、行人、障碍物、交通灯、标志和复杂场景模板。"],
        ],
        [1500, 3950, 3910],
        font_size=8.3,
    )

    doc.add_heading("分阶段落地计划", level=2)
    add_numbered(
        doc,
        [
            "第一阶段：完成CARLA连接、地图列表、车头前方相机、车辆/行人/障碍物/红绿灯/交通标志真实模型生成、距离标注和任务执行。",
            "第二阶段：完成Three.js拖拽式场景编辑器，支持沿车道前方X米布置实体、参数化保存模板、任务队列和报告。",
            "第三阶段：完成AI算法在线接入、传感器帧同步、控制闭环、故障注入、鲁棒性/泛化测试指标。",
            "第四阶段：接入OpenSCENARIO/OpenDRIVE与RoadRunner工具链，形成标准化场景资产库。",
            "第五阶段：按招标方验收强度，引入商业平台进行传感器/HIL精度增强或作为对标验证环境。",
        ],
    )

    doc.add_heading("采购与自研建议", level=2)
    add_table(
        doc,
        ["决策项", "建议"],
        [
            ["投标演示", "优先使用CARLA自研原型，最快展示“选地图、车头视角、拖拽实体、执行测试、生成报告”的完整链路。"],
            ["正式交付", "以CARLA为可控内核，同时保留商业平台适配接口，避免后期被单一仿真器锁死。"],
            ["场景资产", "不要只靠手工写脚本生成场景，应建设OpenX资产链路和模型库。"],
            ["高保真传感器", "如验收要求接近真实雷达/激光雷达物理效果，需采购或合作商业传感器仿真平台。"],
            ["Web体验", "Three.js用于编辑器和模型预览，不替代CARLA物理仿真；前端所有拖拽结果都要转成后端场景命令。"],
        ],
        [1600, 7760],
        font_size=8.8,
    )


def add_risk_section(doc: Document) -> None:
    doc.add_heading("七、主要技术难点与风险", level=1)
    add_table(
        doc,
        ["风险", "说明", "缓解建议"],
        [
            ["真实模型与CARLA Actor不一致", "网页能显示glTF模型，不代表CARLA能以同样模型参与物理碰撞、传感器感知和交通逻辑。", "建立“展示模型 + 仿真Actor + 语义标签 + 碰撞体”的资产规范。"],
            ["传感器真实性不足", "开源仿真器适合算法开发和功能验证，但不一定满足车规级传感器物理精度。", "明确验收口径；必要时接入dSPACE/IPG/VTD/DRIVE Sim对标。"],
            ["视频流卡顿影响演示", "前端视频流不是仿真能力本身，但会直接影响用户感知。", "状态走WebSocket，视频采用低延迟编码；编辑视角尽量用Three.js本地渲染，执行视角再看CARLA流。"],
            ["场景标准落地复杂", "OpenSCENARIO/OpenDRIVE语义丰富，拖拽式编辑到标准文件并非简单JSON保存。", "先定义受控场景模板，再逐步扩展标准覆盖范围。"],
            ["闭环时序难", "AI算法、传感器帧、车辆控制、仿真tick不同步会导致结果不可复现。", "采用同步模式、统一仿真时钟、记录输入输出帧号和延迟。"],
            ["商业平台锁定", "商业软件能力强，但接口、License、部署方式可能限制二开。", "采购前要求厂商提供SDK、Web集成、OpenX、数据导出和私有化部署POC。"],
        ],
        [1700, 3650, 4010],
        header_fill=WARN_FILL,
        font_size=8.3,
    )


def add_references(doc: Document) -> None:
    doc.add_heading("八、参考资料", level=1)
    references = [
        ("招标文件", str(TENDER_DOCX)),
        ("Tencent TAD Sim GitHub", "https://github.com/Tencent/TAD_Sim"),
        ("CARLA Python API documentation", "https://carla.readthedocs.io/en/latest/python_api/"),
        ("NVIDIA Autonomous Vehicle Simulation", "https://developer.nvidia.com/drive/simulation"),
        ("dSPACE AURELION Sensor Simulation", "https://www.dspace.com/en/inc/home/products/sw/experimentandvisualization/aurelion_sensor-realistic_sim.cfm"),
        ("IPG Automotive CarMaker", "https://www.ipg-automotive.com/solutions/product-portfolio/carmaker"),
        ("MathWorks RoadRunner Scenario", "https://www.mathworks.com/products/roadrunner-scenario.html"),
        ("MathWorks Scenario Import and Export", "https://www.mathworks.com/help/driving/scenario-import-and-export.html"),
        ("Cadence Virtual Test Drive", "https://www.cadence.com/en_US/home/tools/msc-software/virtual-test-drive.html"),
        ("ASAM OpenSCENARIO overview", "https://www.asam.net/standards/detail/openscenario/"),
    ]
    for label, url in references:
        p = doc.add_paragraph()
        set_paragraph_spacing(p, after=4, line=1.1)
        r = p.add_run(f"{label}: {url}")
        set_run_font(r, size=9.5, color=GRAY)


def build_report() -> None:
    doc = Document()
    configure_styles(doc)
    add_cover(doc)
    add_requirement_section(doc)
    add_scoring_section(doc)
    add_platform_analysis(doc)
    add_fit_and_difficulty(doc)
    add_current_project_gap(doc)
    add_recommendation(doc)
    add_risk_section(doc)
    add_references(doc)

    OUTPUT_DOCX.parent.mkdir(parents=True, exist_ok=True)
    doc.save(OUTPUT_DOCX)
    print(OUTPUT_DOCX)


if __name__ == "__main__":
    build_report()
