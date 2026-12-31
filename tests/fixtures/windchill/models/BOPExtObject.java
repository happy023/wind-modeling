package org.example.model;

import com.ptc.windchill.annotations.metadata.*;
import wt.fc.WTObject;
import wt.util.WTException;

/**
 * BOPExtObject是一个记录扩展信息的对象
 * BOPExtObject设计有一些缺陷：字段和索引功能不明确。
 * 后面新迁移可考虑使用category1 category2 category3添加为联合索引，去掉relatedOid字段
 */
@GenAsPersistable(superClass = WTObject.class, extendable = true, properties = {
        @GeneratedProperty(name = "category",
                type = String.class,
                supportedAPI = SupportedAPI.PUBLIC,
                javaDoc = "分类 - 大分类，比如区分功能",
                constraints = @PropertyConstraints(required = true),
                columnProperties = @ColumnProperties(index = true)),
        @GeneratedProperty(name = "category1",
                type = String.class,
                supportedAPI = SupportedAPI.PUBLIC,
                javaDoc = "分类1 - 二级分类，比如区分功能的具体数据"),
        @GeneratedProperty(name = "category2",
                type = String.class,
                supportedAPI = SupportedAPI.PUBLIC,
                javaDoc = "分类2 - 三级分类"),
        @GeneratedProperty(name = "attrName",
                type = String.class,
                supportedAPI = SupportedAPI.PUBLIC,
                javaDoc = "属性名"),
        @GeneratedProperty(name = "attrValue",
                type = String.class,
                supportedAPI = SupportedAPI.PUBLIC,
                javaDoc = "属性值",
                constraints = @PropertyConstraints(upperLimit = 1333)),
        @GeneratedProperty(name = "attrValueBlob",
                type = String.class,
                supportedAPI = SupportedAPI.PUBLIC,
                javaDoc = "属性值-大文本",
                columnProperties = @ColumnProperties(columnType = ColumnType.BLOB)),
        @GeneratedProperty(name = "attr01",
                type = String.class,
                supportedAPI = SupportedAPI.PUBLIC,
                javaDoc = "备用属性1",
                constraints = @PropertyConstraints(upperLimit = 1333)),
        @GeneratedProperty(name = "attr02",
                type = String.class,
                supportedAPI = SupportedAPI.PUBLIC,
                javaDoc = "备用属性2",
                constraints = @PropertyConstraints(upperLimit = 1333)),
        @GeneratedProperty(name = "attr03",
                type = String.class,
                supportedAPI = SupportedAPI.PUBLIC,
                javaDoc = "备用属性3",
                constraints = @PropertyConstraints(upperLimit = 1333))})
public class BOPExtObject extends _BOPExtObject {
    static final long serialVersionUID = 1L;

    public BOPExtObject() {
    }

    public static BOPExtObject newBOPExtObject() throws WTException {
        BOPExtObject instance = new BOPExtObject();
        instance.initialize();
        return instance;
    }
}
