package org.example.model;

import com.ptc.windchill.annotations.metadata.ColumnProperties;
import com.ptc.windchill.annotations.metadata.GenAsPersistable;
import com.ptc.windchill.option.config.ConfigSpecManaged;
import com.ptc.windchill.annotations.metadata.IconProperties;
import com.ptc.windchill.annotations.metadata.PropertyConstraints;
import com.ptc.windchill.annotations.metadata.Serialization;

import com.ptc.windchill.annotations.metadata.GeneratedProperty;
import wt.eff.EffManagedVersion;
import wt.effectivity.EffectivityManageable;
import wt.enterprise.RevisionControlled;
import wt.esi.Releasable;
import wt.inf.container.WTContained;
import wt.option.Expressionable;
import wt.type.TypeDefinitionInfo;
import wt.type.Typed;
import wt.ufid.Federatable;
import wt.util.WTException;
import wt.util.WTPropertyVetoException;

@SuppressWarnings({ "unused", "deprecation" })
@GenAsPersistable(
		superClass = RevisionControlled.class,
		interfaces = {Typed.class, Federatable.class,Expressionable.class, WTContained.class, Releasable.class, EffManagedVersion.class, EffectivityManageable.class,ConfigSpecManaged.class},
		serializable = Serialization.EXTERNALIZABLE_BASIC,
		properties = {
				@GeneratedProperty(name = "major", type = String.class,
						javaDoc = "专业",columnProperties = @ColumnProperties(index = true),
			            constraints=@PropertyConstraints(upperLimit = 200,required=false)),
				@GeneratedProperty(name="auxiliaryProcess", type=int.class,
	            		javaDoc = "是否辅助工序", columnProperties = @ColumnProperties(index = true),
	            		constraints=@PropertyConstraints(required=false)),
				@GeneratedProperty(name="matchblank", type=String.class,
        				javaDoc = "匹配料坯", columnProperties = @ColumnProperties(index = true),
        				constraints=@PropertyConstraints(upperLimit = 100,required=false)),
				@GeneratedProperty(name="division", type=String.class,
						javaDoc = "事业部", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 400,required=false)),
				@GeneratedProperty(name="view", type=String.class,
						javaDoc = "工厂", columnProperties = @ColumnProperties(index = true,columnName="ProcessConfigMethodView"),
						constraints=@PropertyConstraints(upperLimit = 100,required=false)),
				@GeneratedProperty(name="controlcode", type=String.class,
						javaDoc = "控制码", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 100,required=false)),
				@GeneratedProperty(name="refWorkHourNumber", type=String.class,
						javaDoc = "工时定额编号", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 100,required=false)),
				@GeneratedProperty(name="refWorkHourMaster", type=String.class,
						javaDoc = "工时定额Master", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 150,required=false)),
				@GeneratedProperty(name="opName", type=String.class,
						javaDoc = "工序名称", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 600,required=false)),
				@GeneratedProperty(name="opContent", type=String.class,
						javaDoc = "工序内容", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 4000,required=false)),
				@GeneratedProperty(name="preOperation", type=String.class,
						javaDoc = "前置方法", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 100,required=false)),
				@GeneratedProperty(name="preOperationMaster", type=String.class,
						javaDoc = "前置方法Master", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 150,required=false)),
				@GeneratedProperty(name="nextOperation", type=String.class,
						javaDoc = "后置方法", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 100,required=false)),
				@GeneratedProperty(name="nextOperationMaster", type=String.class,
						javaDoc = "后置方法Master", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 150,required=false)),
				@GeneratedProperty(name="priority", type=int.class,
        				javaDoc = "优先级", columnProperties = @ColumnProperties(index = true),
        				constraints=@PropertyConstraints(required=false)),
				@GeneratedProperty(name="blankOperation", type=int.class,
						javaDoc = "是否料坯工序", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(required=false)),
				@GeneratedProperty(name="megerToOperations", type=String.class,
						javaDoc = "合并至工序", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 2000,required=false)),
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
		foreignKeys = {
				@com.ptc.windchill.annotations.metadata.GeneratedForeignKey(name = "ProcessConfigMethodMasterIteration",
				foreignKeyRole = @com.ptc.windchill.annotations.metadata.ForeignKeyRole(
						name = "master",
						type = ProcessConfigMethodMaster.class, cascade = false,
						constraints = @com.ptc.windchill.annotations.metadata.PropertyConstraints(required = true)
				),
				myRole = @com.ptc.windchill.annotations.metadata.MyRole(name = "iteration", cascade = false))
				},
		derivedProperties = {
				@com.ptc.windchill.annotations.metadata.DerivedProperty(name = "number", derivedFrom = "master>number", supportedAPI = com.ptc.windchill.annotations.metadata.SupportedAPI.PUBLIC),
				@com.ptc.windchill.annotations.metadata.DerivedProperty(name = "name", derivedFrom = "master>name", supportedAPI = com.ptc.windchill.annotations.metadata.SupportedAPI.PUBLIC)
				},
		iconProperties = @IconProperties(standardIcon = "netmarkets/jsp/ext/example/resources/images/processmethod16.png"))
public class ProcessConfigMethod extends _ProcessConfigMethod {

	static final long serialVersionUID = 1L;

	public String getNumber() {
		try {
			return ((ProcessConfigMethodMaster) getMaster()).getNumber();
		} catch (NullPointerException localNullPointerException) {
		}
		return null;
	}

	public void setNumber(String paramString) throws WTPropertyVetoException {
		((ProcessConfigMethodMaster) getMaster()).setNumber(paramString);
	}

	public String getName() {
		try {
			return ((ProcessConfigMethodMaster) getMaster()).getName();
		} catch (NullPointerException localNullPointerException) {
		}
		return null;
	}

	public void setName(String paramString) throws WTPropertyVetoException {
		((ProcessConfigMethodMaster) getMaster()).setName(paramString);
	}

	public static ProcessConfigMethod newProcessConfigMethod() throws WTException {
		ProcessConfigMethod localProcessConfigMethod = new ProcessConfigMethod();
		localProcessConfigMethod.initialize();
		return localProcessConfigMethod;
	}

	public static ProcessConfigMethod newProcessConfigMethod(String paramString1, String paramString2) throws WTException {
		ProcessConfigMethod localProcessConfigMethod = newProcessConfigMethod();
		try {
			localProcessConfigMethod.setName(paramString1);
			localProcessConfigMethod.setNumber(paramString2);
		} catch (WTPropertyVetoException localWTPropertyVetoException) {
			throw new WTException(localWTPropertyVetoException);
		}
		return localProcessConfigMethod;
	}

	public String getFlexTypeIdPath() {
		return null;
	}

	public TypeDefinitionInfo getTypeDefinitionInfo() {
		return null;
	}

	public Object getValue() {
		return null;
	}

	public void setValue(String paramString1, String paramString2) {
	}
}
