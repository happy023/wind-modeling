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
			            constraints=@PropertyConstraints(upperLimit = 100,required=false)),
				@GeneratedProperty(name = "needBlank", type = String.class,
						javaDoc = "添加料坯",columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 200,required=false)),
				@GeneratedProperty(name="division", type=String.class,
						javaDoc = "事业部", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 400,required=false)),
				@GeneratedProperty(name="view", type=String.class,
						javaDoc = "工厂", columnProperties = @ColumnProperties(index = true,columnName="ProcessMaterialDefineView"),
						constraints=@PropertyConstraints(upperLimit = 200,required=false)),
				@GeneratedProperty(name="spec", type=String.class,
						javaDoc = "材料规格", columnProperties = @ColumnProperties(index = true),
						constraints=@PropertyConstraints(upperLimit = 500,required=false)),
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
				@com.ptc.windchill.annotations.metadata.GeneratedForeignKey(name = "ProcessMaterialDefineMasterIteration",
				foreignKeyRole = @com.ptc.windchill.annotations.metadata.ForeignKeyRole(
						name = "master",
						type = ProcessMaterialDefineMaster.class, cascade = false,
						constraints = @com.ptc.windchill.annotations.metadata.PropertyConstraints(required = true)
				),
				myRole = @com.ptc.windchill.annotations.metadata.MyRole(name = "iteration", cascade = false))
				},
		derivedProperties = {
				@com.ptc.windchill.annotations.metadata.DerivedProperty(name = "number", derivedFrom = "master>number", supportedAPI = com.ptc.windchill.annotations.metadata.SupportedAPI.PUBLIC),
				@com.ptc.windchill.annotations.metadata.DerivedProperty(name = "name", derivedFrom = "master>name", supportedAPI = com.ptc.windchill.annotations.metadata.SupportedAPI.PUBLIC)
				},
		iconProperties = @IconProperties(standardIcon = "netmarkets/jsp/ext/example/resources/images/definepart16.png"))
public class ProcessMaterialDefine extends _ProcessMaterialDefine {

	static final long serialVersionUID = 1L;

	public String getNumber() {
		try {
			return ((ProcessMaterialDefineMaster) getMaster()).getNumber();
		} catch (NullPointerException localNullPointerException) {
		}
		return null;
	}

	public void setNumber(String paramString) throws WTPropertyVetoException {
		((ProcessMaterialDefineMaster) getMaster()).setNumber(paramString);
	}

	public String getName() {
		try {
			return ((ProcessMaterialDefineMaster) getMaster()).getName();
		} catch (NullPointerException localNullPointerException) {
		}
		return null;
	}

	public void setName(String paramString) throws WTPropertyVetoException {
		((ProcessMaterialDefineMaster) getMaster()).setName(paramString);
	}

	public static ProcessMaterialDefine newProcessMaterialDefine() throws WTException {
		ProcessMaterialDefine localProcessMaterialDefine = new ProcessMaterialDefine();
		localProcessMaterialDefine.initialize();
		return localProcessMaterialDefine;
	}

	public static ProcessMaterialDefine newProcessMaterialDefine(String paramString1, String paramString2) throws WTException {
		ProcessMaterialDefine localProcessMaterialDefine = newProcessMaterialDefine();
		try {
			localProcessMaterialDefine.setName(paramString1);
			localProcessMaterialDefine.setNumber(paramString2);
		} catch (WTPropertyVetoException localWTPropertyVetoException) {
			throw new WTException(localWTPropertyVetoException);
		}
		return localProcessMaterialDefine;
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
