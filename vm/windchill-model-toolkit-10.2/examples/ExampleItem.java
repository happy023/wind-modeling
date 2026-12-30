package org.example.model;

import com.ptc.windchill.annotations.metadata.*;
import wt.fc.WTObject;
import wt.util.WTException;

@GenAsPersistable(superClass = WTObject.class, properties = {
    @GeneratedProperty(name = "itemCode", type = String.class, javaDoc = "Item code",
        columnProperties = @ColumnProperties(index = true),
        constraints = @PropertyConstraints(required = true, upperLimit = 64)),
    @GeneratedProperty(name = "itemLabel", type = String.class, javaDoc = "Display name",
        constraints = @PropertyConstraints(upperLimit = 128))
}, tableProperties = @TableProperties(tableName = "ExampleItem", oracleTableSize = OracleTableSize.LARGE))
public class ExampleItem extends _ExampleItem {
    static final long serialVersionUID = 1L;

    public static ExampleItem newExampleItem() throws WTException {
        ExampleItem item = new ExampleItem();
        item.initialize();
        return item;
    }
}
