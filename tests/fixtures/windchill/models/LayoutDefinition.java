package org.example.model;

import com.ptc.windchill.annotations.metadata.*;
import wt.fc.WTObject;
import wt.util.WTException;

@GenAsPersistable(
        superClass=WTObject.class,
        properties={
                @GeneratedProperty(
                        name="typeName",
                        type=String.class,
                        javaDoc="类型",
                        constraints=@PropertyConstraints(upperLimit=2000,required=false)
                ),
                @GeneratedProperty(
                        name="workType",
                        type=String.class,
                        javaDoc="工种",
                        constraints=@PropertyConstraints(upperLimit=2000,required=false)
                ),
                @GeneratedProperty(
                        name="operationName",
                        javaDoc="操作名",
                        type=String.class,
                        constraints=@PropertyConstraints(upperLimit=2000,required=false)
                ),@GeneratedProperty(
                        name="layoutData",
                        type=String.class,
                       columnProperties =  @ColumnProperties(columnName = "layoutData",
                                columnType = ColumnType.INLINE_BLOB
                         ),
                        javaDoc="布局",
                        constraints=@PropertyConstraints(required=false)
                ),@GeneratedProperty(
                        name="exAttri1",
                        type=String.class,
                        javaDoc="备用属性1，该属性已经被用来记录视图",
                        constraints=@PropertyConstraints(upperLimit=4000,required=false)
                ),@GeneratedProperty(
                        name="exAttri2",
                        type=String.class,
                        javaDoc="备用属性2",
                        constraints=@PropertyConstraints(upperLimit=4000,required=false)
                ),@GeneratedProperty(
                        name="exAttri3",
                        type=String.class,
                        javaDoc="备用属性3",
                        constraints=@PropertyConstraints(upperLimit=4000,required=false)
                ),@GeneratedProperty(
                        name="exAttri4",
                        type=String.class,
                        javaDoc="备用属性4",
                        constraints=@PropertyConstraints(upperLimit=4000,required=false)
                ),@GeneratedProperty(
                        name="exAttri5",
                        type=String.class,
                        javaDoc="备用属性5",
                        constraints=@PropertyConstraints(upperLimit=4000,required=false)
                ),@GeneratedProperty(
                        name="exAttri6",
                        type=String.class,
                        javaDoc="备用属性6",
                        constraints=@PropertyConstraints(upperLimit=4000,required=false)
                ),@GeneratedProperty(
                        name="exAttri7",
                        type=String.class,
                        javaDoc="备用属性7",
                        constraints=@PropertyConstraints(upperLimit=4000,required=false)
                ),@GeneratedProperty(
                        name="exAttri8",
                        type=String.class,
                       columnProperties =  @ColumnProperties(columnName = "exAttri8",
                                columnType = ColumnType.INLINE_BLOB
                         ),
                        javaDoc="备用属性8",
                        constraints=@PropertyConstraints(required=false)
                ),@GeneratedProperty(
                        name="exAttri19",
                        type=String.class,
                       columnProperties =  @ColumnProperties(columnName = "exAttri9",
                                columnType = ColumnType.INLINE_BLOB
                         ),
                        javaDoc="备用属性9",
                        constraints=@PropertyConstraints(required=false)
                ),@GeneratedProperty(
                        name="exAttri10",
                        type=String.class,
                       columnProperties =  @ColumnProperties(columnName = "exAttri10",
                                columnType = ColumnType.INLINE_BLOB
                         ),
                        javaDoc="备用属性10",
                        constraints=@PropertyConstraints(required=false)
                )
        },
        tableProperties = @TableProperties(
                tableName = "LayoutDefinition",
                compositeIndex1 = "+ typeName + workType + operationName",
                oracleTableSize = OracleTableSize.MEDIUM
       )
)
public class LayoutDefinition extends _LayoutDefinition {
    static final long serialVersionUID = 1;

    public static LayoutDefinition newLayoutDefinition() throws WTException {
        final LayoutDefinition instance = new LayoutDefinition();
        instance.initialize();
        return instance;
    }
}
