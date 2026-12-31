package org.example.model;

import com.ptc.windchill.annotations.metadata.ColumnProperties;
import com.ptc.windchill.annotations.metadata.GenAsPersistable;
import com.ptc.windchill.annotations.metadata.GeneratedProperty;
import com.ptc.windchill.annotations.metadata.PropertyConstraints;
import com.ptc.windchill.annotations.metadata.TableProperties;
import wt.fc.WTObject;
import wt.util.WTException;

@GenAsPersistable(superClass=WTObject.class,
properties={
    @GeneratedProperty(name="sketchNumber", type=String.class,
            javaDoc = "编号", columnProperties = @ColumnProperties(index = true),
            constraints=@PropertyConstraints(upperLimit = 100,required=false)),
    @GeneratedProperty(name="sketchName", type=String.class,
            javaDoc = "图片名称", columnProperties = @ColumnProperties(index = true),
            constraints=@PropertyConstraints(upperLimit = 200,required=false)),
    @GeneratedProperty(name="path", type=String.class,
    		javaDoc = "上传路径", columnProperties = @ColumnProperties(index = true),
    		constraints=@PropertyConstraints(upperLimit = 4000,required=false)),
    @GeneratedProperty(name="description", type=String.class,
    		javaDoc = "图片说明", columnProperties = @ColumnProperties(index = true),
    		constraints=@PropertyConstraints(upperLimit = 4000,required=false)),
    @GeneratedProperty(name="sortId", type=Integer.class,
			javaDoc = "排序", columnProperties = @ColumnProperties(index = true),
			constraints=@PropertyConstraints(required=false))
    },
    tableProperties = @TableProperties(
            tableName = "ProcessSketchMap",
            oracleTableSize = com.ptc.windchill.annotations.metadata.OracleTableSize.LARGE
    )
)
public class ProcessSketchMap extends _ProcessSketchMap{
    static final long serialVersionUID = 1;
    public static ProcessSketchMap newProcessSketchMap() throws WTException {
        final ProcessSketchMap instance = new ProcessSketchMap();
        instance.initialize();
        return instance;
    }
}
