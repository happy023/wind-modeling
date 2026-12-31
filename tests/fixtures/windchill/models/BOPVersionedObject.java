package org.example.model;

import com.ptc.windchill.annotations.metadata.*;
import wt.fc.WTObject;

@GenAsPersistable(superClass = WTObject.class,
        extendable = true,
        properties = {
                @GeneratedProperty(
                        name = "dataVersion",
                        type = String.class,
                        javaDoc = "准版本",
                        constraints = @PropertyConstraints(required = true),
                        columnProperties = @ColumnProperties(index = true)),
                @GeneratedProperty(
                        name = "relatedObjId",
                        type = String.class,
                        javaDoc = "关联的对象oid",
                        constraints = @PropertyConstraints(required = true),
                        columnProperties = @ColumnProperties(index = true)),
        })
public abstract class BOPVersionedObject extends _BOPVersionedObject {
    static final long serialVersionUID = 1L;

    public BOPVersionedObject() {
    }
}
