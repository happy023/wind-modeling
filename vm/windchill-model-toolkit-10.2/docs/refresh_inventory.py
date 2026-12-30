from pathlib import Path
from zipfile import ZipFile
from hashlib import sha256
from collections import Counter
import csv
root=Path(__file__).resolve().parent.parent
docs=root/'docs'
roles={'ant':'Ant 启动与任务','bin':'Ant 构建定义','srclib':'编译、注解处理与 SQL 工具依赖','fc':'持久化基类及元数据','util':'工具类与 AppStarter','pds':'持久化读写接口','method':'方法服务相关依赖','pom':'持久化对象管理','identity':'对象标识','introspection':'元数据解析','vc':'版本引用和外键','codebase':'安装标识、注册与运行配置'}
def group(n):
 return n.split('/')[2] if n.startswith('codebase/wt/') else n.split('/')[0]
def source(n):
 return {'codebase/wt.properties':'本地最小配置','codebase/modelRegistry.properties':'由源注册表筛选'}.get(n,'原工具包同路径')
zpath=root/'runtime.zip'
with ZipFile(zpath) as z:
 names=sorted(z.namelist())
 assert len(names)==len(set(names)) and not z.testzip()
 data=[(n,roles[group(n)],source(n),z.getinfo(n).file_size,sha256(z.read(n)).hexdigest()) for n in names if not n.endswith('/')]
with (docs/'runtime-files.csv').open('w',encoding='utf-8-sig',newline='') as f:
 writer=csv.writer(f)
 writer.writerow(['相对 WT_HOME 路径','用途','来源','字节数','SHA-256'])
 writer.writerows(data)
(docs/'inventory.txt').write_bytes(''.join(f'{h}  {n}\n' for n,_,_,_,h in data).encode())
print(len(data),sum(x[3] for x in data),sha256(zpath.read_bytes()).hexdigest())
