package org.example.model;

import com.ptc.windchill.annotations.metadata.GenAsPersistable;
import com.ptc.windchill.annotations.metadata.Serialization;

import wt.enterprise.Master;
import wt.fc.IdentificationObject;
import wt.inf.container.WTContained;
import wt.option.ExpressionMember;
import wt.ufid.Federatable;
import wt.util.WTException;

@GenAsPersistable(
		superClass = Master.class,
		interfaces = {Federatable.class, ExpressionMember.class,WTContained.class},
		serializable = Serialization.EXTERNALIZABLE_BASIC,
		properties = {
				@com.ptc.windchill.annotations.metadata.GeneratedProperty(name = "number", type = String.class, supportedAPI = com.ptc.windchill.annotations.metadata.SupportedAPI.PUBLIC, javaDoc = "The number for the ProcessConfigMethod.", constraints = @com.ptc.windchill.annotations.metadata.PropertyConstraints(stringCase = com.ptc.windchill.annotations.metadata.StringCase.UPPER_CASE, changeable = com.ptc.windchill.annotations.metadata.Changeable.VIA_OTHER_MEANS, upperLimit = 100, required = true), columnProperties = @com.ptc.windchill.annotations.metadata.ColumnProperties(columnName = "ProcessConfigMethodNumber", unique = true)),
				@com.ptc.windchill.annotations.metadata.GeneratedProperty(name = "name", type = String.class, supportedAPI = com.ptc.windchill.annotations.metadata.SupportedAPI.PUBLIC, javaDoc = "The name for the ProcessConfigMethod.", constraints = @com.ptc.windchill.annotations.metadata.PropertyConstraints(changeable = com.ptc.windchill.annotations.metadata.Changeable.VIA_OTHER_MEANS, upperLimit = 200, required = true), columnProperties = @com.ptc.windchill.annotations.metadata.ColumnProperties(columnName = "ProcessConfigMethodName"))}
		)
public class ProcessConfigMethodMaster extends _ProcessConfigMethodMaster {
	static final long serialVersionUID = 1L;

	public IdentificationObject getIdentificationObject() throws WTException {
		return ProcessConfigMethodMasterIdentity.newProcessConfigMethodMasterIdentity(this);
	}

	public static ProcessConfigMethodMaster newProcessConfigMethodMaster() throws WTException {
		ProcessConfigMethodMaster localAMItemMaster = new ProcessConfigMethodMaster();
		localAMItemMaster.initialize();
		return localAMItemMaster;
	}
}
