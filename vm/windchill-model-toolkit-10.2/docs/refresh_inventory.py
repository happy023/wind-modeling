from pathlib import Path
from hashlib import sha256
from collections import Counter
import csv
root=Path(__file__).resolve().parent.parent
docs=root/'docs'
roles={'ant':'Ant 启动与任务','bin':'Ant 构建定义','srclib':'编译、注解处理与 SQL 工具依赖','fc':'持久化基类及元数据','util':'工具类与 AppStarter','pds':'持久化读写接口','method':'方法服务相关依赖','pom':'持久化对象管理','identity':'对象标识','introspection':'元数据解析','vc':'版本引用和外键','content':'内容与附件接口','inf':'容器相关接口','codebase':'安装标识、注册与运行配置','com':'PTC 扩展接口（选项集与 MPMLink）','access':'访问控制','admin':'管理域','analytics':'分析对象接口','aum':'计量单位','build':'构建接口','change2':'更改管理','configuration':'配置管理','eff':'有效性','effectivity':'有效性管理','enterprise':'版本化业务对象','esi':'企业数据接口','federation':'联邦对象','folder':'文件夹','generic':'通用扩展接口','iba':'属性值','index':'索引接口','lifecycle':'生命周期','locks':'对象锁','maturity':'成熟度','meeting':'会议对象','notify':'通知','objecttag':'对象标签','occurrence':'装配关系','option':'选项集','org':'组织','ownership':'所有权','part':'部件','projmgmt':'项目管理','recent':'最近访问','representation':'表示法','team':'团队','translate':'翻译','type':'类型系统','ufid':'联邦标识','workflow':'工作流'}
def group(n):
 return n.split('/')[2] if n.startswith('codebase/wt/') else n.split('/')[0]
def source(n):
 if n.endswith('/ConfigSpecManaged.ClassInfo.ser'): return '同版本 Releasable 标记接口模板生成，非厂商原件'
 if n.startswith('codebase/com/ptc/windchill/option/'): return 'OptionsCore.jar'
 if n.startswith('codebase/com/ptc/windchill/mpml/'): return 'MPMLink.jar'
 return {'codebase/wt.properties':'本地最小配置','codebase/modelRegistry.properties':'由源注册表筛选'}.get(n,'原工具包同路径')
runtime=root/'runtime'
files=[p for p in runtime.rglob('*') if p.is_file()]
names=sorted(p.relative_to(runtime).as_posix() for p in files)
assert len(names)==len(set(names))
by_name={p.relative_to(runtime).as_posix():p for p in files}
data=[(n,roles[group(n)],source(n),by_name[n].stat().st_size,sha256(by_name[n].read_bytes()).hexdigest()) for n in names]
with (docs/'runtime-files.csv').open('w',encoding='utf-8-sig',newline='') as f:
 writer=csv.writer(f)
 writer.writerow(['相对 WT_HOME 路径','用途','来源','字节数','SHA-256'])
 writer.writerows(data)
(docs/'inventory.txt').write_bytes(''.join(f'{h}  {n}\n' for n,_,_,_,h in data).encode())
print(len(data),sum(x[3] for x in data))
