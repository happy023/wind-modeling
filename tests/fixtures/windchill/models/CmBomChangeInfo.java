package org.example.model;

import java.io.Externalizable;
import java.sql.Timestamp;

import com.ptc.windchill.annotations.metadata.ColumnProperties;
import com.ptc.windchill.annotations.metadata.GenAsPersistable;
import com.ptc.windchill.annotations.metadata.GeneratedProperty;
import com.ptc.windchill.annotations.metadata.PropertyConstraints;
import com.ptc.windchill.annotations.metadata.TableProperties;

import wt.fc.WTObject;
import wt.util.WTException;

@GenAsPersistable(superClass = WTObject.class, interfaces = Externalizable.class, properties = {
	@GeneratedProperty(name="actionType", type=String.class,
            javaDoc = "执行方式", columnProperties = @ColumnProperties(index = true),
            constraints=@PropertyConstraints(upperLimit = 50, required=false)),
	@GeneratedProperty(name="woCode", type=String.class,
		    javaDoc = "EWO号", columnProperties = @ColumnProperties(index = true),
		    constraints=@PropertyConstraints(upperLimit = 50, required=false)),
    @GeneratedProperty(name="orderNumber", type=String.class,
            javaDoc = "订货号", columnProperties = @ColumnProperties(index = true),
            constraints=@PropertyConstraints(upperLimit = 50, required=false)),
    @GeneratedProperty(name="partNumber", type=String.class,
            javaDoc = "物料编号", constraints=@PropertyConstraints(upperLimit = 50, required=false)),
    @GeneratedProperty(name="epg", type=String.class,
    		javaDoc = "物料的EPG分类", constraints=@PropertyConstraints(upperLimit = 50,required=false)),
    @GeneratedProperty(name="ffc", type=String.class,
			javaDoc = "物料的位置号", constraints=@PropertyConstraints(upperLimit = 50,required=false)),
    @GeneratedProperty(name="amount", type=double.class,
			javaDoc = "数量", constraints=@PropertyConstraints(required=false)),
    @GeneratedProperty(name="startDate", type=Timestamp.class,
			javaDoc = "生效时间", columnProperties = @ColumnProperties(index = true)),
    @GeneratedProperty(name="endDate", type=Timestamp.class,
			javaDoc = "失效时间", columnProperties = @ColumnProperties(index = true)),
    @GeneratedProperty(name="mbomID", type=String.class,
			javaDoc = "GBOM系统行项目ID", constraints=@PropertyConstraints(upperLimit = 50,required=false)),
    @GeneratedProperty(name="str_1", type=String.class,
            javaDoc = "str_1", constraints=@PropertyConstraints(upperLimit = 500, required=false)),
    @GeneratedProperty(name="str_2", type=String.class,
    		javaDoc = "str_2", constraints=@PropertyConstraints(upperLimit = 500, required=false)),
    @GeneratedProperty(name="str_3", type=String.class,
    		javaDoc = "str_3", constraints=@PropertyConstraints(upperLimit = 500, required=false)),
    @GeneratedProperty(name="str_4", type=String.class,
    		javaDoc = "str_4", constraints=@PropertyConstraints(upperLimit = 500, required=false)),
    @GeneratedProperty(name="str_5", type=String.class,
			javaDoc = "str_5", constraints=@PropertyConstraints(upperLimit = 500, required=false)),
    @GeneratedProperty(name="timestamp_1", type=Timestamp.class,
			javaDoc = "timestamp_1",constraints = @PropertyConstraints(required = false)),
    @GeneratedProperty(name="timestamp_2", type=Timestamp.class,
			javaDoc = "timestamp_2", constraints = @PropertyConstraints(required = false)),
    @GeneratedProperty(name="boolean_1", type=boolean.class,
			javaDoc = "boolean_1", constraints = @PropertyConstraints(required = false)),
    @GeneratedProperty(name="boolean_2", type=boolean.class,
			javaDoc = "boolean_2", constraints = @PropertyConstraints(required = false)),
    @GeneratedProperty(name="number_1", type=Number.class,
			javaDoc = "number_1", constraints = @PropertyConstraints(required = false)),
    @GeneratedProperty(name="number_2", type=Number.class,
			javaDoc = "number_2", constraints = @PropertyConstraints(required = false))
    },
    tableProperties = @TableProperties(
    		compositeIndex1 = "+ orderNumber + startDate",
    		compositeIndex2 = "+ orderNumber + startDate + actionType",
            tableName = "CmBomChangeInfo",
            oracleTableSize = com.ptc.windchill.annotations.metadata.OracleTableSize.LARGE
    )
)
public class CmBomChangeInfo extends _CmBomChangeInfo{
    static final long serialVersionUID = 1;
    public static CmBomChangeInfo newCmBomChangeInfo() throws WTException {
        final CmBomChangeInfo instance = new CmBomChangeInfo();
        instance.initialize();
        return instance;
    }
}
