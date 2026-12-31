package org.example.model;

import com.ptc.windchill.annotations.metadata.ColumnProperties;
import com.ptc.windchill.annotations.metadata.GenAsPersistable;
import com.ptc.windchill.annotations.metadata.PropertyConstraints;
import com.ptc.windchill.annotations.metadata.TableProperties;
import com.ptc.windchill.annotations.metadata.GeneratedProperty;
import wt.fc.WTObject;
import wt.util.WTException;

@GenAsPersistable(superClass=WTObject.class,
		properties = {
				@GeneratedProperty(name = "refAccessoryQuotaId", type = long.class,
						javaDoc = "关联的辅料定额的id",columnProperties = @ColumnProperties(index = true),
			            constraints=@PropertyConstraints(required=false)),
				@GeneratedProperty(name="calcType", type=String.class,
						javaDoc = "计算类型", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 100,required=false)),
				@GeneratedProperty(name="combineDesc", type=String.class,
						javaDoc = "辅料组成类型", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 500,required=false)),
				@GeneratedProperty(name="mainFeature", type=String.class,
						javaDoc = "主特征", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 2000,required=false)),
				@GeneratedProperty(name="features", type=String.class,
						javaDoc = "模型特征选择", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 4000,required=false)),
				@GeneratedProperty(name="params", type=String.class,
						javaDoc = "参数内码", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 4000,required=false)),
				@GeneratedProperty(name="paramConfig", type=String.class,
						javaDoc = "选择的参数配置", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 4000,required=false)),
				@GeneratedProperty(name="formula", type=String.class,
						javaDoc = "计算公式", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 4000,required=false)),
				@GeneratedProperty(name="formulaVariables", type=String.class,
						javaDoc = "公式变量", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 2000,required=false)),
				@GeneratedProperty(name="groupIndex", type=int.class,
    					javaDoc = "标识动态的数量", columnProperties = @ColumnProperties(index = true),
    					constraints=@PropertyConstraints(required=false)),
				@GeneratedProperty(name="str_1", type=String.class,
						javaDoc = "str_1", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 500, required=false)),
				@GeneratedProperty(name="str_2", type=String.class,
	    				javaDoc = "str_2", columnProperties = @ColumnProperties(index = true),
	    				constraints=@PropertyConstraints(upperLimit = 500, required=false)),
				@GeneratedProperty(name="str_3", type=String.class,
	    				javaDoc = "str_3", columnProperties = @ColumnProperties(index = true),
	    				constraints=@PropertyConstraints(upperLimit = 500, required=false)),
				@GeneratedProperty(name="str_4", type=String.class,
	    				javaDoc = "str_4", columnProperties = @ColumnProperties(index = true),
	    				constraints=@PropertyConstraints(upperLimit = 500, required=false)),
				@GeneratedProperty(name="str_5", type=String.class,
						javaDoc = "str_5", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 500, required=false))
				},
		 		tableProperties = @TableProperties(
		            tableName = "AQRowItem",
		            oracleTableSize = com.ptc.windchill.annotations.metadata.OracleTableSize.LARGE
		 		)
		)
public class AQRowItem extends _AQRowItem {
	static final long serialVersionUID = 1L;

	public static AQRowItem newAQRowItem() throws WTException {
		final AQRowItem instance = new AQRowItem();
		instance.initialize();
		return instance;
	}
}
