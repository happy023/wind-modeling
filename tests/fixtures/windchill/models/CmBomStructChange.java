package org.example.model;

import com.ptc.windchill.annotations.metadata.*;
import wt.fc.ObjectReference;
import wt.fc.WTObject;
import wt.util.WTException;
import wt.vc.VersionReference;

import java.io.Externalizable;

@GenAsPersistable(superClass = WTObject.class, interfaces = Externalizable.class, properties = {
    @GeneratedProperty(name="mecnid", type= String.class,
    		javaDoc = "mecnId",  columnProperties = @ColumnProperties(index = true), constraints = @PropertyConstraints(upperLimit = 50,required = false)),
    @GeneratedProperty(name="beforeParentObject", type= VersionReference.class,
            javaDoc = "改前父项", columnProperties = @ColumnProperties(index = true), constraints = @PropertyConstraints(required = false)),
    @GeneratedProperty(name="beforeChildObject", type= VersionReference.class,
            javaDoc = "改前子项", columnProperties = @ColumnProperties(index = true), constraints = @PropertyConstraints(required = false)),
    @GeneratedProperty(name="afterParentObject", type= VersionReference.class,
            javaDoc = "改后父项", columnProperties = @ColumnProperties(index = true), constraints = @PropertyConstraints(required = false)),
    @GeneratedProperty(name="afterChildObject", type= VersionReference.class,
            javaDoc = "改后子项", columnProperties = @ColumnProperties(index = true), constraints = @PropertyConstraints(required = false)),
    @GeneratedProperty(name="beforeLink", type= ObjectReference.class,
    		javaDoc = "改前link", columnProperties = @ColumnProperties(index = true), constraints = @PropertyConstraints(required = false)),
    @GeneratedProperty(name="afterLink", type= ObjectReference.class,
            javaDoc = "改后link", columnProperties = @ColumnProperties(index = true), constraints = @PropertyConstraints(required = false)),
    @GeneratedProperty(name="beforeMark", type= String.class,
            javaDoc = "改前唯一标识", constraints = @PropertyConstraints(upperLimit = 500,required = false)),
    @GeneratedProperty(name="afterMark", type= String.class,
            javaDoc = "改后唯一标识",  constraints = @PropertyConstraints(upperLimit = 500,required = false)),
    @GeneratedProperty(name="changeType", type= String.class,
            javaDoc = "变更类型", constraints = @PropertyConstraints(upperLimit = 100,required = false)),
    @GeneratedProperty(name="mcount", type= String.class,
            javaDoc = "序号",  constraints = @PropertyConstraints(upperLimit = 10,required = false)),
    @GeneratedProperty(name="groupNumber", type= String.class,
            javaDoc = "组号",   columnProperties = @ColumnProperties(index = true), constraints = @PropertyConstraints(upperLimit = 20,required = false)),
    @GeneratedProperty(name="stageMaterialNumber", type= String.class,
                javaDoc = "阶段物料号",   columnProperties = @ColumnProperties(index = true), constraints = @PropertyConstraints(upperLimit = 20,required = false)),
    @GeneratedProperty(name="mecnChildId", type= String.class,
            javaDoc = "mecn子号",  constraints = @PropertyConstraints(upperLimit = 100,required = false)),
    @GeneratedProperty(name="changeReason", type= String.class,
            javaDoc = "更改原因", constraints = @PropertyConstraints(upperLimit = 200, required = false)),
    @GeneratedProperty(name="matingIdentification", type= String.class,
            javaDoc = "配套标识", constraints = @PropertyConstraints(upperLimit = 20, required = false)),
    @GeneratedProperty(name="interchangeability", type= String.class,
            javaDoc = "互换性", constraints = @PropertyConstraints(upperLimit = 10, required = false)),
    @GeneratedProperty(name="synMarkers", type= String.class, javaDoc = "同步标记",
            constraints = @PropertyConstraints(upperLimit = 10, required = false)),
    @GeneratedProperty(name="mainMaterial", type= String.class,
            javaDoc = "主物料", constraints = @PropertyConstraints(upperLimit = 20, required = false)),
    @GeneratedProperty(name="changeDetailNumber", type= String.class,
            javaDoc = "EBOM变更单序号", constraints = @PropertyConstraints(upperLimit = 100, required = false)),
    @GeneratedProperty(name="workState", type= String.class,
            javaDoc = "工件状态", constraints = @PropertyConstraints(upperLimit = 100, required = false)),
    @GeneratedProperty(name="productInventory", type= String.class,
            javaDoc = "制品库存",  constraints = @PropertyConstraints(upperLimit = 50, required = false)),
    @GeneratedProperty(name="productHandlingOpinions", type= String.class,
            javaDoc = "制品处理意见", constraints = @PropertyConstraints(upperLimit = 500, required = false)),
    @GeneratedProperty(name="breakPointForm", type= String.class,
            javaDoc = "断点形式", constraints = @PropertyConstraints(upperLimit = 20, required = false)),
    @GeneratedProperty(name="implementationDate", type= String.class,
            javaDoc = "实施日期",  constraints = @PropertyConstraints(upperLimit = 20, required = false)),
    @GeneratedProperty(name="batchNumber", type= String.class,
            javaDoc = "批次号", constraints = @PropertyConstraints(upperLimit = 2000, required = false)),
    @GeneratedProperty(name="supplier", type= String.class,
            javaDoc = "供应商", constraints = @PropertyConstraints(upperLimit = 500, required = false)),
    @GeneratedProperty(name="involveDept", type= String.class,
            javaDoc = "涉及部门",  constraints = @PropertyConstraints(upperLimit = 2000, required = false)),
    @GeneratedProperty(name="inTransitInventoryCZYJ", type= String.class,
            javaDoc = "在途库存处理意见", constraints = @PropertyConstraints(upperLimit = 500, required = false)),
    @GeneratedProperty(name="supplierInventoryCZYJ", type= String.class,
            javaDoc = "供应商库存处理意见", constraints = @PropertyConstraints(upperLimit = 500, required = false)),
    @GeneratedProperty(name="sparePartsInventoryCZYJ", type= String.class,
            javaDoc = "备件库存处理意见", constraints = @PropertyConstraints(upperLimit = 500, required = false)),
    @GeneratedProperty(name="onlineInstallationNumberCZYJ", type= String.class,
            javaDoc = "在线安装处理意见", constraints = @PropertyConstraints(upperLimit = 500, required = false)),

    @GeneratedProperty(name="remark", type= String.class,
            javaDoc = "备注",  constraints = @PropertyConstraints(upperLimit = 2000, required = false)),

    @GeneratedProperty(name="str_1", type=String.class,
            javaDoc = "str_1", constraints=@PropertyConstraints(upperLimit = 200, required=false)),
    @GeneratedProperty(name="str_2", type=String.class,
            javaDoc = "str_2", constraints=@PropertyConstraints(upperLimit = 200, required=false)),
    @GeneratedProperty(name="str_3", type=String.class,
            javaDoc = "str_3", constraints=@PropertyConstraints(upperLimit = 200, required=false)),
    @GeneratedProperty(name="str_4", type=String.class,
            javaDoc = "str_4", constraints=@PropertyConstraints(upperLimit = 200, required=false)),
    @GeneratedProperty(name="str_5", type=String.class,
            javaDoc = "str_5", constraints=@PropertyConstraints(upperLimit = 200, required=false)),
    @GeneratedProperty(name="str_6", type=String.class,
            javaDoc = "str_6", constraints=@PropertyConstraints(upperLimit = 500, required=false)),
    @GeneratedProperty(name="str_7", type=String.class,
            javaDoc = "str_7", constraints=@PropertyConstraints(upperLimit = 500, required=false)),
    @GeneratedProperty(name="str_8", type=String.class,
            javaDoc = "str_8", constraints=@PropertyConstraints(upperLimit = 500, required=false)),
    @GeneratedProperty(name="str_9", type=String.class,
            javaDoc = "str_9", constraints=@PropertyConstraints(upperLimit = 2000, required=false)),
    @GeneratedProperty(name="str_10", type=String.class,
            javaDoc = "str_10", constraints=@PropertyConstraints(upperLimit = 2000, required=false))
    },
    tableProperties = @TableProperties(
            compositeIndex1 = "+ mecnid + beforeMark + afterMark + changeType",
            tableName = "CmBomStructChange",
            oracleTableSize = OracleTableSize.LARGE
    )
)
public class CmBomStructChange extends _CmBomStructChange{
    static final long serialVersionUID = 1;
    public static CmBomStructChange newCmBomStructChange() throws WTException {
        final CmBomStructChange instance = new CmBomStructChange();
        instance.initialize();
        return instance;
    }
}
