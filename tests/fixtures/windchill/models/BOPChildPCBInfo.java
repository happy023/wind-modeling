package org.example.model;

import com.ptc.windchill.annotations.metadata.*;
import wt.util.WTException;


/**
 * PCB子板信息
 */
@GenAsPersistable(superClass = BOPVersionedObject.class,
        derivedProperties = {
//                不需要继承，除非有特殊要求比当前类的名称和父类不一样
//                @DerivedProperty(
//                        name = "dataVersion", derivedFrom = "dataVersion", type = String.class),
//                @DerivedProperty(
//                        name = "relatedObjId", derivedFrom = "relatedObjId", type = String.class),
        },
        extendable = true,
        properties = {
                @GeneratedProperty(name = "partNumber",
                        type = String.class,
                        supportedAPI = SupportedAPI.PUBLIC,
                        javaDoc = "零件版本"),
                @GeneratedProperty(name = "viewName",
                        type = String.class,
                        supportedAPI = SupportedAPI.PUBLIC,
                        javaDoc = "零件版本"),
                @GeneratedProperty(name = "barcodeData",
                        type = String.class,
                        supportedAPI = SupportedAPI.PUBLIC,
                        javaDoc = "条码信息"),
                @GeneratedProperty(name = "usage",
                        type = String.class,
                        supportedAPI = SupportedAPI.PUBLIC,
                        javaDoc = "分板后用途"),
                @GeneratedProperty(name = "moistureSensitivityInfo",
                        type = String.class,
                        supportedAPI = SupportedAPI.PUBLIC,
                        javaDoc = "潮敏管理信息"),
                @GeneratedProperty(name = "rowIndex",
                        type = Integer.class,
                        supportedAPI = SupportedAPI.PUBLIC,
                        javaDoc = "顺序号"),
                @GeneratedProperty(name = "attr01",
                        type = String.class,
                        supportedAPI = SupportedAPI.PUBLIC,
                        javaDoc = "备用属性1",
                        constraints = @PropertyConstraints(upperLimit = 1333)),
                @GeneratedProperty(name = "attr02",
                        type = String.class,
                        supportedAPI = SupportedAPI.PUBLIC,
                        javaDoc = "备用属性2",
                        constraints = @PropertyConstraints(upperLimit = 1333))})
public class BOPChildPCBInfo extends _BOPChildPCBInfo {
    static final long serialVersionUID = 1;

    public BOPChildPCBInfo() {
    }

    public static BOPChildPCBInfo newBOPChildPCBInfo() throws WTException {
        BOPChildPCBInfo instance = new BOPChildPCBInfo();
        instance.initialize();
        return instance;
    }
}
