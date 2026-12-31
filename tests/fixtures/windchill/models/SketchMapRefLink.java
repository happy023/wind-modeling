package org.example.model;

import com.ptc.windchill.annotations.metadata.Cardinality;
import com.ptc.windchill.annotations.metadata.GenAsBinaryLink;
import com.ptc.windchill.annotations.metadata.GeneratedRole;
import com.ptc.windchill.annotations.metadata.IconProperties;
import com.ptc.windchill.annotations.metadata.Serialization;
import com.ptc.windchill.annotations.metadata.SupportedAPI;
import com.ptc.windchill.annotations.metadata.TableProperties;

import wt.content.FormatContentHolder;
import wt.fc.ObjectToObjectLink;
import wt.fc.WTObject;
import wt.iba.value.IBAHolder;
import wt.type.TypeDefinitionInfo;
import wt.type.Typed;
import wt.util.WTException;

@GenAsBinaryLink(superClass = ObjectToObjectLink.class, interfaces = { FormatContentHolder.class, Typed.class, wt.type.TypeManaged.class,
		IBAHolder.class }, serializable = Serialization.EXTERNALIZABLE_BASIC,

    roleA=@GeneratedRole(name="usedBy", type=WTObject.class, supportedAPI=SupportedAPI.PUBLIC, cardinality=Cardinality.ONE_TO_MANY),
    roleB=@GeneratedRole(name="uses", type=ProcessSketchMap.class, supportedAPI=SupportedAPI.PUBLIC, cardinality=Cardinality.ONE_TO_MANY, owner=false),
    tableProperties=@TableProperties(compositeUnique1="+roleAObjectRef.key.id+roleBObjectRef.key.id+typeDefinitionReference.key.id+typeDefinitionReference.key.branchId", tableName="SketchMapRefLink"),
    iconProperties=@IconProperties(standardIcon="wt/clients/images/WTUnknown.gif",
    openIcon="wt/clients/images/WTUnknown.gif"))

public class SketchMapRefLink extends _SketchMapRefLink {
	static final long serialVersionUID = 1;

	public static SketchMapRefLink newSketchMapRefLink(WTObject roleA, ProcessSketchMap roleB) throws WTException {
		SketchMapRefLink materialPartLink = new SketchMapRefLink();
		materialPartLink.initialize(roleA, roleB);
		return materialPartLink;
	}

	@Override
	public String getFlexTypeIdPath() {
		return null;
	}

	@Override
	public TypeDefinitionInfo getTypeDefinitionInfo() {
		return null;
	}

	@Override
	public Object getValue() {
		return null;
	}

	@Override
	public void setValue(String arg0, String arg1) {

	}
}
