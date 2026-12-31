package org.example.model;

import com.ptc.windchill.annotations.metadata.GenAsPersistable;
import com.ptc.windchill.annotations.metadata.GeneratedProperty;
import com.ptc.windchill.annotations.metadata.PropertyConstraints;
import wt.fc.InvalidAttributeException;
import wt.fc.WTObject;
import wt.util.WTException;

/**
 */
@GenAsPersistable(
        superClass = WTObject.class,
        interfaces = {wt.content.FormatContentHolder.class},
        properties = {
                @GeneratedProperty(
                        name = "name",
                        javaDoc = "名称",
                        type = String.class,
                        constraints = @PropertyConstraints(required = true)),
                @GeneratedProperty(
                        name = "description",
                        javaDoc = "描述",
                        type = String.class),
                @GeneratedProperty(
                        name = "imgHash",
                        javaDoc = "图片文件Hash",
                        type = String.class,
                        constraints = @PropertyConstraints(required = true, upperLimit = 100)),
                @GeneratedProperty(
                        name = "relatedId",
                        javaDoc = "关联的对象，实际存储的时候不一定需要这个属性；" +
                                "可以按需把图片的id存到业务数据上" +
                                "也可以把业务数据的id存到这个图片上",
                        type = String.class)
        })


public class BOPStructPicture extends _BOPStructPicture {
    static final long serialVersionUID = 1;

    public static BOPStructPicture newBOPStructPicture() throws WTException {
        final BOPStructPicture instance = new BOPStructPicture();
        instance.initialize();
        return instance;
    }

    @Override
    public void checkAttributes() throws InvalidAttributeException {
        super.checkAttributes();
    }
}
