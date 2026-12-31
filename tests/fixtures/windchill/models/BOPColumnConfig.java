package org.example.model;

import com.ptc.windchill.annotations.metadata.ColumnProperties;
import com.ptc.windchill.annotations.metadata.GenAsPersistable;
import com.ptc.windchill.annotations.metadata.GeneratedProperty;
import com.ptc.windchill.annotations.metadata.PropertyConstraints;
import wt.fc.InvalidAttributeException;
import wt.fc.WTObject;
import wt.util.WTException;

/**
 * BOP表格列配置
 */
@GenAsPersistable(
        superClass = WTObject.class,
        interfaces = {},
        properties = {
                @GeneratedProperty(
                        name = "tableId",
                        type = String.class,
                        javaDoc = "关联的Table对象",
                        columnProperties = @ColumnProperties(index = true),
                        constraints = @PropertyConstraints(required = true)),
                @GeneratedProperty(
                        name = "typeName",
                        type = String.class,
                        javaDoc = "所属类型",
                        constraints = @PropertyConstraints(required = true)),
                @GeneratedProperty(
                        name = "attrType",
                        type = String.class,
                        javaDoc = "值类型:基础属性 - MBA;全局软属性 - IBA",
                        constraints = @PropertyConstraints(required = true)),
                @GeneratedProperty(
                        name = "columnName", //列名，对应extJs的dataIndex
                        type = String.class,
                        constraints = @PropertyConstraints(required = true)),
                @GeneratedProperty(
                        name = "columnIndex",
                        type = Integer.class,
                        javaDoc = "列位置/顺序",
                        constraints = @PropertyConstraints(required = true)),
                @GeneratedProperty(
                        name = "titleName",
                        type = String.class,
                        javaDoc = "列名称",
                        constraints = @PropertyConstraints(required = true)),
                @GeneratedProperty(
                        name = "columnWidth",
                        type = Double.class,
                        javaDoc = "列宽度",
                        constraints = @PropertyConstraints(required = true)),
                @GeneratedProperty(
                        name = "javaType",
                        type = String.class,
                        javaDoc = "类型"),
                @GeneratedProperty(
                        name = "jsCmpType",
                        type = String.class,
                        javaDoc = "类型"),
                @GeneratedProperty(
                        name = "hidden",
                        type = Boolean.class,
                        javaDoc = "是否隐藏"),
                @GeneratedProperty(
                        name = "extStr1",
                        type = String.class,
                        constraints = @PropertyConstraints(upperLimit = 1333)),
                @GeneratedProperty(
                        name = "extStr2",
                        type = String.class,
                        constraints = @PropertyConstraints(upperLimit = 1333)),
                @GeneratedProperty(
                        name = "extStr3",
                        type = String.class,
                        constraints = @PropertyConstraints(upperLimit = 1333))
        })
public class BOPColumnConfig extends _BOPColumnConfig {
    static final long serialVersionUID = 1;

    public static BOPColumnConfig newBOPColumnConfig() throws WTException {
        final BOPColumnConfig instance = new BOPColumnConfig();
        instance.initialize();
        return instance;
    }

    @Override
    public void checkAttributes() throws InvalidAttributeException {
        super.checkAttributes();
    }
}
