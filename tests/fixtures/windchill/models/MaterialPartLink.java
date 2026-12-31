package org.example.model;

import com.ptc.windchill.annotations.metadata.Cardinality;
import com.ptc.windchill.annotations.metadata.GenAsBinaryLink;
import com.ptc.windchill.annotations.metadata.GeneratedRole;
import com.ptc.windchill.annotations.metadata.IconProperties;
import com.ptc.windchill.annotations.metadata.PropertyConstraints;
import com.ptc.windchill.annotations.metadata.SupportedAPI;
import com.ptc.windchill.annotations.metadata.TableProperties;
import wt.iba.value.IBAHolder;
import wt.part.WTPartMaster;
import wt.type.TypeDefinitionInfo;
import wt.type.Typed;
import wt.util.WTException;
import wt.vc.Iterated;
import wt.vc.Mastered;
import wt.vc.struct.IteratedUsageLink;

@GenAsBinaryLink(superClass=IteratedUsageLink.class, interfaces={Typed.class, IBAHolder.class},
    properties={
    		@com.ptc.windchill.annotations.metadata.GeneratedProperty(name = "condition", type = String.class, javaDoc = "定义匹配条件",constraints=@PropertyConstraints(upperLimit = 4000)),
    		@com.ptc.windchill.annotations.metadata.GeneratedProperty(name = "roleBView", type = String.class, javaDoc = "零部件的视图",constraints=@PropertyConstraints(upperLimit = 200)),
            @com.ptc.windchill.annotations.metadata.GeneratedProperty(name = "modelFeature", type = String.class, javaDoc = "模型特征记录",constraints=@PropertyConstraints(upperLimit = 2000)),
            @com.ptc.windchill.annotations.metadata.GeneratedProperty(name = "paramConfig", type = String.class, javaDoc = "定义的参数配置编号",constraints=@PropertyConstraints(upperLimit = 4000)),
        },
    roleA=@GeneratedRole(name="usedBy", type=ProcessMaterialDefine.class, supportedAPI=SupportedAPI.PUBLIC, cardinality=Cardinality.ONE_TO_MANY),
    roleB=@GeneratedRole(name="uses", type=WTPartMaster.class, supportedAPI=SupportedAPI.PUBLIC, cardinality=Cardinality.ONE_TO_MANY, owner=false),
    tableProperties=@TableProperties(compositeUnique1="+roleAObjectRef.key.id+roleBObjectRef.key.id+typeDefinitionReference.key.id+typeDefinitionReference.key.branchId", tableName="MaterialPartLink"),
    iconProperties=@IconProperties(standardIcon="wt/clients/images/WTUnknown.gif",
    openIcon="wt/clients/images/WTUnknown.gif"))

public class MaterialPartLink extends _MaterialPartLink{
  static final long serialVersionUID = 1L;

  public static MaterialPartLink newMaterialPartLink(Iterated paramIterated, Mastered paramMastered)
    throws WTException
  {
    MaterialPartLink localLink = new MaterialPartLink();
    localLink.initialize(paramIterated, paramMastered);
    return localLink;
  }

  public TypeDefinitionInfo getTypeDefinitionInfo()
  {
    return null;
  }

  public Object getValue() {
      return null;
  }

  public void setValue(String s, String s1) {

  }

  public String getFlexTypeIdPath() {
      return null;
  }
}
