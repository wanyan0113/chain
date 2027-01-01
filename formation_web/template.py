"""Generate a standalone, fillable role/distance v2 workbook using OOXML."""
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZipFile, ZIP_DEFLATED

sheets = [
('填写指南','项目|填写要求|示例或单位'),
('任务目标','任务编号|目标编号|目标类型|开始秒|模拟距离|任务目标谓词|所需活动（逗号分隔）'),
('装备清单','装备编号|可用（是或否）|并发容量|消耗型（是或否）|库存|冷却秒'),
('能力属性','装备编号|属性类别|目标类型|来源能力|能量预算 kJ|能力等级|作用范围|处理上限|转发容量|已配备|支持任务目标'),
('角色距离参数','装备编号|活动|基础时长 s|基础精度 0–1|基础成本 元|每距离增加秒|每距离精度损失|每距离增加元'),
('任务装备条件','任务编号|装备编号|属性类别|目标距离|质量|最低质量|最长秒数|能耗 kJ|来源关系|来源边界通过'),
('通信关系','任务编号|起点装备|起点类别|终点装备|终点类别|可通信|可控制|声明距离|距离上限'),
('中继路径','任务编号|起点装备|起点类别|终点装备|终点类别|中继编号（按顺序逗号分隔）'),
('中继参数','任务编号|中继装备编号|中继时长 s|中继成本 元'),
('实验配置','正常环境强度|轻度环境强度|严苛环境强度|流水路数|运行模式|备用上限|最大检查数')]
guide=[
['填写顺序','先填任务目标和装备，再填写属性、距离模型、任务条件以及通信。','蓝色标题为列名，首行固定。'],
['当前范围','配套十五任务角色距离模拟 v2；沿用固定案例的本体、活动目录和规则。','仅用于填表，网页读取统一 JSON。'],
['任务目标','任务编号和目标编号分别唯一，以下各页引用同一任务编号。距离为模拟值。','job-T1 / T1 / moonwell / 0 / 82 / completed / observe,decide,act'],
['装备清单','每台物理装备一行。布尔值统一填写是或否；零与留空含义不同。','uid-1 / 是 / 3 / 否 / 0 / 0'],
['能力属性','每台装备每种属性类别一行。类别填 sensor、processor、effector 或 forwarding。','传感与执行填作用范围，处理填处理上限，中继填转发容量。'],
['角色距离参数','每个装备与活动组合一行。活动填 observe、decide 或 act。仅中继装备填中继参数。','uid-1 / observe / 3.6 / 0.92 / 4.1 / 0.02 / 0.0006 / 0.022'],
['计算方法','耗时和成本按基值加距离乘系数；精度按基值减距离乘系数，最低为零。','精度 92% 填 0.92。'],
['任务装备条件','任务、装备和类别共同定位一行。类别为 insight、coordination、manifestation，距离与目标页一致。','job-T1 / uid-1 / insight / 82 / 0.85549775 / 0.65 / 12 / 10.8445 / 否 / 是'],
['通信关系','按方向填写；通信和控制分别声明。距离与上限按案例的声明关系填写。','端点类别可含 forwarding；禁止把未知连接默认开放。'],
['中继路径','每条允许路径单独一行。中继顺序与传播方向一致，直连在通信关系声明。','中继参数按任务与中继装备分别填写。'],
['实验配置','三个环境强度在 0–1 之间严格递增。流水填 3 或 4。','0 / 0.4 / 0.8 / 3 / 快速生产 / 0 / 1'],
['数据性质','输入为人工模拟值。能力属性供推理，角色距离参数用于指标计算。','模板未连接网页导入；请另存副本。']]


def build(path,tables=None,instructions=None,records=None):
    sheets_local=sheets if tables is None else [sheets[0],*tables]
    ns='http://schemas.openxmlformats.org/spreadsheetml/2006/main'
    rel='http://schemas.openxmlformats.org/officeDocument/2006/relationships'
    office='application/vnd.openxmlformats-officedocument.spreadsheetml.'
    with ZipFile(path,'w',ZIP_DEFLATED) as z:
        def put(key,content):
            z.writestr(key,'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'+content)
        def links(items):
            return '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'+''.join(
                f'<Relationship Id="rId{i}" Type="{rel}/{kind}" Target="{target}"/>' for i,(kind,target) in enumerate(items,1))+'</Relationships>'
        put('_rels/.rels',links([('officeDocument','xl/workbook.xml')]))
        files=[('worksheet',f'worksheets/sheet{i}.xml') for i in range(1,len(sheets_local)+1)]+[('styles','styles.xml')]
        put('xl/_rels/workbook.xml.rels',links(files))
        put('[Content_Types].xml','<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'+
            ''.join(f'<Override PartName="/xl/{f}" ContentType="{office}{k}+xml"/>' for k,f in files+[('sheet.main','workbook.xml')])+'</Types>')
        put('xl/workbook.xml',f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets>'+''.join(
            f'<sheet name="{name}" sheetId="{i}" r:id="rId{i}"/>' for i,(name,_) in enumerate(sheets_local,1))+'</sheets></workbook>')
        put('xl/styles.xml',f'<styleSheet xmlns="{ns}"><fonts count="2"><font><sz val="11"/><name val="Microsoft YaHei"/></font><font><b/><color rgb="FFFFFFFF"/><sz val="11"/><name val="Microsoft YaHei"/></font></fonts><fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF225AC8"/></patternFill></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs><cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"><alignment wrapText="1" vertical="center"/></xf><xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFill="1" applyFont="1"/></cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
        for i,(_,cols) in enumerate(sheets_local,1):
            fields=cols.split('|')
            widths=[22,68,64] if i==1 else [max(18,len(v)*2+5) for v in fields]
            content=f'<worksheet xmlns="{ns}"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" state="frozen"/></sheetView></sheetViews><cols>'
            content+=''.join(f'<col min="{k}" max="{k}" width="{v}" customWidth="1"/>' for k,v in enumerate(widths,1))+'</cols><sheetData>'
            for j,cells in enumerate([fields]+((instructions or guide) if i==1 else records[i-2] if records else []),1):
                content+=f'<row r="{j}" ht="{33 if j==1 else 55 if i==1 else 23}" customHeight="1">'+''.join(
                    f'<c r="{chr(65+k)}{j}" t="inlineStr" s="{int(j==1)}"><is><t>{escape(v)}</t></is></c>' for k,v in enumerate(cells))+'</row>'
            put(f'xl/worksheets/sheet{i}.xml',content+'</sheetData></worksheet>')


if __name__=='__main__':
    build(Path(__file__).resolve().parents[1]/'excel_entry/templates/十五任务角色距离空白.xlsx')
