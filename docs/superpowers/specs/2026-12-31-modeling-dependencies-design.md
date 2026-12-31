# 离线建模依赖调查与取舍

本次只调查。目标是让指定 Windchill 版本、补丁、已安装模块和模型集合的离线结果与对应安装一致。未知模型需要重新验证。

## 工作区快照

三个工具包都已展开 runtime，local_backend.py 优先复制目录，仍兼容旧 zip。按文件后缀统计，包含 Ant。

|版本|class|ser|jar|
|---|---:|---:|---:|
|10.2|5583|959|16|
|11|5661|2035|16|
|12|1704|102|18|

WC12 尚未同步业务依赖扩充。两端脚本使用的具体类路径以各自版本的 bin/tools.xml 及其导入文件为准。

## 证据

[PTC 建模教程](https://support.ptc.com/help/windchill/r2027.0.0.0/en/Windchill_Help_Center/customization/WCCG_Oview_CustTutorial_ModelNewDoc.html)说明编译、生成 ClassInfo 和 SQL 的流程，版本较新。[PTC 安装配置指南](https://support.ptc.com/WCMS/files/135950/en/WCInstallConfigGuide.pdf#page=225)在 PLM Connector 示例中说明注解库来源。没有查到针对 10.2/11/12 的官方离线最小清单。

WC11 的 modeling.ps1 依次执行 class 和按包执行 sql_script。runtime/bin/tools.xml 第 110、126、146、228、261、1389 行附近分别定义生成工具、处理器、编译路径、模块筛选、生成组合路径和 SQL 默认路径。用 ant -f bin/tools.xml outputClasspath -Docp=processor.class.path 查看展开值，替换为 wnc.class.path、sysgen.kitchensink.class.path 可检查其他路径。务必在配好环境和空目录的工作副本中运行。

在临时副本用 Corretto 8u462 和 _JAVA_OPTIONS=-verbose:class 跑 WC11 examples，生成 13 个文件。srclib 中加载过类的有 AnnotationProcessing、Annotations、CommonCore、commons-collections、InstallUtil、log4j、SystemGeneration、WtLogR。未观察到 CommonXml、gnu-getopt、saxon、xercesImpl、xmlParserAPIs 加载类。类加载日志无法覆盖 javac 读取的符号、资源读取及未走到的分支，暂不据此删库。

扫描 D:/vm/windchill-model-toolkit-11/windchill/srclib 下 331 个 JAR 的条目，未找到任何以 .ClassInfo.ser 结尾的条目。WTPart 和 WTObject 在 Foundation.jar，MPMResourceMaster 在 MPMLink.jar，ConfigSpecManaged 在 OptionsCore.jar。原 codebase 有 WTPart.ClassInfo.ser。仓库 README 记录 ConfigSpecManaged.ClassInfo.ser 来自其他接口模板，需取同补丁且安装对应模块的实例验证。

WC11 的 2035 个 ser 包括 1030 个 ClassInfo、1005 个 RB。逐字节比对上述 D 盘 codebase，1029 个 ClassInfo 一致，唯一没有同路径原件的是 ConfigSpecManaged。5661 个 class 中 5645 个一致，16 个没有同路径原件。未对 RB 做内容比对。

## 推荐的采集和验收方法

1. 每个版本单独保存基准。以匹配安装的只读副本跑 examples、历史失败模型和真实组合，分开记录 class、sql_script。确保无上次生成物、用户 Ant 库或外部类路径干扰。
2. 保留工具链、构建 XML 和必要配置。建立按完整相对路径查询的 codebase 与 JAR 条目索引，记录源文件、版本、哈希和路径顺序。遇到同名不同内容按实际解析来源核验。不要整包导入生产配置。
3. 用 javac -verbose 记录编译读取，用 JVM 类加载日志记录处理器和生成器。Windows 用 Process Monitor 过滤该进程树对安装目录的打开与读取，Linux 用 strace -f -e trace=%file。分别记录成功和缺失探测。打开 JAR 可能仅为扫描，必要时跟踪 Java 层资源条目。静态分析父类、接口、签名、注解、关联两端及生成的 _ 类，用于补齐候选。
4. 对实际查询的 ClassInfo、注册表键和属性单独溯源。缺失时回查匹配安装，无法取得的标为未验证。不要把所有失败探测当必需项，也不要从相似接口推导官方元数据。
5. 在空目录重建候选集，分组移除再回归。对照基准检查生成源码、类签名、ClassInfo 的父类与属性、SQL 的表列、索引和约束。忽略已确认的时间戳等差异。记录每组保留原因和触发模型。新模型失败时输出缺项与候选来源，复测后才更新清单。

单靠整包复制会引入无关模块，单靠 jdeps 会漏资源，单个样例的追踪只能覆盖已执行路径。采用分版本清单和基准回归，保留可复核的范围。

## WC11 实测定稿

后续按用户要求仅实施 WC11。以原 7,775 文件的离线运行时为基准，Windows Corretto 8u462 一次输入 vm/examples 的 83 个模型。采集 Ant 和 SQL 子 JVM 通过 FileInputStream、RandomAccessFile、ZipFile 打开文件的尝试，与运行时清单取交集并保留 ant.bat。373 个候选文件回归通过。对配置分别做消融试验。

|单独移除|结果|
|---|---|
|installed.properties|编译失败，缺少生成类|
|modelRegistry.properties|SQL 生成失败，IteratedUsageLink 未注册|
|ConfigSpecManaged.ClassInfo.ser|SQL 生成失败，找不到该接口元数据|
|tool/SystemGeneration/service.properties|全量输出一致，移除。wt.properties 保留原配置值|

最终保留 372 个文件，6,131,457 字节。未保留 RB.ser、CommonXml、gnu-getopt、saxon、xercesImpl、xmlParserAPIs。回归产物清单和工具位于 vm/windchill-model-toolkit-11/docs。无探针结果与原包有、无探针的基准全部一致。重采精简版仍得到 372 个文件。未穷举所有子集，未连接生产服务器，无法据此证明模板元数据与官方一致或覆盖所有业务模型。
