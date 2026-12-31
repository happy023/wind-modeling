package org.example.model;

import com.ptc.windchill.annotations.metadata.ColumnProperties;
import com.ptc.windchill.annotations.metadata.GenAsPersistable;
import com.ptc.windchill.annotations.metadata.GeneratedProperty;
import com.ptc.windchill.annotations.metadata.PropertyConstraints;
import com.ptc.windchill.annotations.metadata.TableProperties;
import wt.fc.WTObject;
import wt.util.WTException;

@GenAsPersistable(superClass=WTObject.class,
properties={
    @GeneratedProperty(name="roleAkey", type=String.class,
            javaDoc = "关联对象类型",
            		constraints=@PropertyConstraints(upperLimit = 500)),
    @GeneratedProperty(name="roleAid", type=Long.class,
            javaDoc = "当前工艺方法oid", columnProperties = @ColumnProperties(index = true)),
    @GeneratedProperty(name="roleBkey", type=String.class,
            javaDoc = "关联的工艺方法对象类型字符串",
            constraints=@PropertyConstraints(upperLimit = 500)),
    @GeneratedProperty(name="roleBid", type=Long.class,
            javaDoc = "关联的工艺方法对象类型字符串", columnProperties = @ColumnProperties(index = true)),
    @GeneratedProperty(name="roleBMasterId", type=Long.class,
    		javaDoc = "关联的工艺方法masterOid", columnProperties = @ColumnProperties(index = true)),
    @GeneratedProperty(name="sort", type=int.class,
			javaDoc = "排序", columnProperties = @ColumnProperties(index = true)),
    @GeneratedProperty(name="linkType", type=int.class,
    		javaDoc = "关联的类型", columnProperties = @ColumnProperties(index = true)),
    @GeneratedProperty(name="str_1", type=String.class,javaDoc = "预留字段1",
            constraints=@PropertyConstraints(upperLimit = 500)),
    @GeneratedProperty(name="str_2", type=String.class,javaDoc = "预留字段2",
            constraints=@PropertyConstraints(upperLimit = 500)),
    @GeneratedProperty(name="str_3", type=String.class,javaDoc = "预留字段3",
            constraints=@PropertyConstraints(upperLimit = 2000)),
    @GeneratedProperty(name="str_4", type=String.class,javaDoc = "预留字段4",
            constraints=@PropertyConstraints(upperLimit = 2000)),
    @GeneratedProperty(name="str_5", type=String.class,javaDoc = "预留字段5",
            constraints=@PropertyConstraints(upperLimit = 4000)),
    @GeneratedProperty(name="str_6", type=String.class,javaDoc = "预留字段6",
            constraints=@PropertyConstraints(upperLimit = 4000))
    },
    tableProperties = @TableProperties(
            tableName = "MethodAssociatedLink",
            oracleTableSize = com.ptc.windchill.annotations.metadata.OracleTableSize.LARGE
    )
)
public class MethodAssociatedLink extends _MethodAssociatedLink{
    static final long serialVersionUID = 1;
    public static MethodAssociatedLink newMethodAssociatedLink() throws WTException {
        final MethodAssociatedLink instance = new MethodAssociatedLink();
        instance.initialize();
        return instance;
    }
}
