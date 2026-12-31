# Windchill 离线建模回归子集

三个工具包共用 [models](models) 下的 23 个 UTF-8 Java 文件。一次传入整个目录，包名为 org.example.model。工具包自己的 examples 仍用于单模型冒烟。83 个模型的完整输入集单独保存在本地用于扩大覆盖和重新采集依赖，运行本子集无需原始目录。

## 验证

从仓库根目录运行。Windows 使用与全量报告相同的 JDK（10.2 用 JDK 7u72，11 用 Corretto 8u462，12 用 JDK 11.0.12）。将最后一个参数换成脚本实际打印的 OK 输出目录，已有 output 时会追加随机后缀。

~~~powershell
$v = '11'
$jdk = 'C:/jdk/corretto-1.8.0_462'
& "./vm/windchill-model-toolkit-$v/modeling.ps1" ./tests/fixtures/windchill/models -JDK $jdk
python tests/fixtures/windchill/verify.py $v "./vm/windchill-model-toolkit-$v/output"
~~~

三个版本各生成 197 个文件。verify.py 从对应工具包的 docs/regression-83.csv 读取基线，核对 23 个输入、23 个生成源码、46 个 class、23 个 ClassInfo 和 78 个单模型 SQL 的 SHA-256。另有 4 个包级 SQL 随输入集合变化，检查引用清单，忽略顺序。20 个建表脚本对应 17 个具体持久化类和 3 个关联类。抽象基类和两个非持久化身份类没有独立表。这里只校验文件，不执行 SQL。

## 选样依据

按声明保留 8 种父类、13 种建模注解、13 个接口及其组合、字段类型和约束，再补齐关联、主对象与身份类引用。同结构的业务对象按角色归类。未枚举所有字段长度、名称、业务逻辑和参数排列。

| 样例 | 主要覆盖点 |
| --- | --- |
| ExampleItem | 最小 WTObject、必填、长度、索引 |
| BOPVersionedObject、BOPChildPCBInfo | 可扩展抽象基类、自定义继承 |
| BOPStructPicture | 单独实现 FormatContentHolder |
| BOPExtObject、LayoutDefinition | BLOB、INLINE_BLOB、表大小 |
| AQRowItem、MethodAssociatedLink、BOPColumnConfig | long、Long、Boolean、Double、Integer |
| CmBomChangeInfo、CmBomStructChange | Externalizable、Number、Timestamp、boolean、double、复合索引、对象和版本引用 |
| ProcessConfigMethod、ProcessMaterialDefine 及各自的 Master、MasterKey、MasterIdentity | RevisionControlled、Master、SemanticKey、IdentificationObject、int、String、外键、派生属性、非持久化身份、配置规范与有效性接口 |
| WorkCenterMethodLink、MaterialPartLink | IteratedUsageLink、工作中心与部件主对象、复合唯一约束 |
| ProcessSketchMap、SketchMapRefLink | ObjectToObjectLink、关联角色、内容及类型接口组合 |

接口清单包括 ConfigSpecManaged、EffManagedVersion、EffectivityManageable、ExpressionMember、Expressionable、Externalizable、Federatable、FormatContentHolder、IBAHolder、Releasable、TypeManaged、Typed、WTContained。

保留 Java 文件原始换行以匹配全量哈希。更新样例时同步检查基线、模型数量与场景覆盖。请勿把 output 或运行时副本放入此目录。
