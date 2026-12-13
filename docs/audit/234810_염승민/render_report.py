"""보고서_원본.json을 PDF로 렌더링한다. 외부 저장소·검증 자료를 읽지 않는다."""
import argparse,json,html,re
from pathlib import Path
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.pagesizes import A4
from reportlab.platypus import Paragraph,Table,TableStyle,Spacer,PageBreak,KeepTogether,SimpleDocTemplate
ap=argparse.ArgumentParser();ap.add_argument('--source',type=Path,default=Path(__file__).with_name('보고서_원본.json'));ap.add_argument('--output',type=Path,default=Path(__file__).with_name('234810_염승민_개인기여 요약 및 감사보고서.pdf'));args=ap.parse_args()
d=json.loads(args.source.read_text(encoding='utf-8'))
pdfmetrics.registerFont(TTFont('Korean','C:/Windows/Fonts/malgun.ttf'));pdfmetrics.registerFont(TTFont('KoreanBold','C:/Windows/Fonts/malgunbd.ttf'));pdfmetrics.registerFontFamily('Korean',normal='Korean',bold='KoreanBold')
styles={
'body':ParagraphStyle('body',fontName='Korean',fontSize=10.5,leading=16.8,spaceAfter=7,wordWrap='CJK'),
'small':ParagraphStyle('small',fontName='Korean',fontSize=9,leading=13,spaceAfter=4,wordWrap='CJK'),
'h1':ParagraphStyle('h1',fontName='KoreanBold',fontSize=15,leading=21,spaceBefore=13,spaceAfter=9,keepWithNext=True),
'h2':ParagraphStyle('h2',fontName='KoreanBold',fontSize=11.3,leading=17,spaceBefore=8,spaceAfter=6,keepWithNext=True),
'title':ParagraphStyle('title',fontName='KoreanBold',fontSize=21,leading=30,spaceAfter=12),
'cell':ParagraphStyle('cell',fontName='Korean',fontSize=9,leading=13,wordWrap='CJK'),
'head':ParagraphStyle('head',fontName='KoreanBold',fontSize=9,leading=13,textColor=colors.white,wordWrap='CJK')}
story=[];group=[];in_case=False
def flush():
 global group,in_case
 if group:story.append(KeepTogether(group));group=[]
 in_case=False
for b in d['blocks']:
 if b['type']=='paragraph':
  if b['style']=='h2':
   flush()
   if re.sub('<[^>]*>','',b['text']).startswith(('#172 다른 팀원','#174 기능 5','#173 규격 문서')):in_case=True
  f=Paragraph(b['text'],styles[b['style']])
  (group if in_case else story).append(f)
 elif b['type']=='table':
  cells=[[Paragraph(html.escape(str(x)),styles['head']) for x in b['headers']]]+[[Paragraph(str(x),styles['cell']) for x in row] for row in b['rows']]
  t=Table(cells,colWidths=b['widths'],repeatRows=1,hAlign='LEFT');t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#243d54')),('ROWBACKGROUNDS',(0,1),(-1,-1),[colors.white,colors.HexColor('#f3f6f8')]),('VALIGN',(0,0),(-1,-1),'TOP'),('GRID',(0,0),(-1,-1),.35,colors.HexColor('#d4dce2')),('LEFTPADDING',(0,0),(-1,-1),6),('RIGHTPADDING',(0,0),(-1,-1),6),('TOPPADDING',(0,0),(-1,-1),4),('BOTTOMPADDING',(0,0),(-1,-1),4)]))
  target=group if in_case else story
  if len(b['rows'])<10:
   block=[t,Spacer(1,8)]
   if target and getattr(getattr(target[-1],'style',None),'keepWithNext',False):
    h=target.pop();h.keepWithNext=0;block.insert(0,h)
   target.append(KeepTogether(block))
  else:target.extend([t,Spacer(1,8)])
 else:flush();story.append(PageBreak())
flush()
def footer(c,doc):
 c.setFont('Korean',8);c.setFillColor(colors.HexColor('#65717c'));c.drawRightString(A4[0]-42,24,str(doc.page))
SimpleDocTemplate(str(args.output),pagesize=A4,leftMargin=42,rightMargin=42,topMargin=38,bottomMargin=42,title=d['title'],author=d['author']).build(story,onFirstPage=footer,onLaterPages=footer)
print(args.output)
