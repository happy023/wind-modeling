package org.example.model;

import com.ptc.windchill.annotations.metadata.GenAsUnPersistable;
import com.ptc.windchill.annotations.metadata.Serialization;
import java.io.Externalizable;
import wt.fc.IdentificationObject;
import wt.fc.Identified;
import wt.util.WTException;
import wt.util.WTPropertyVetoException;

@GenAsUnPersistable(superClass = IdentificationObject.class, interfaces = {
		Externalizable.class}, serializable = Serialization.EXTERNALIZABLE_BASIC, properties = {
				@com.ptc.windchill.annotations.metadata.GeneratedProperty(name = "name", type = String.class),
				@com.ptc.windchill.annotations.metadata.GeneratedProperty(name = "number", type = String.class)})
public class ProcessConfigMethodMasterIdentity extends _ProcessConfigMethodMasterIdentity {
	static final long serialVersionUID = 1L;

	public static ProcessConfigMethodMasterIdentity newProcessConfigMethodMasterIdentity(
			ProcessConfigMethodMaster paramProcessConfigMethodMaster) throws WTException {
		ProcessConfigMethodMasterIdentity localProcessConfigMethodMasterIdentity = new ProcessConfigMethodMasterIdentity();
		localProcessConfigMethodMasterIdentity.initialize(paramProcessConfigMethodMaster);
		return localProcessConfigMethodMasterIdentity;
	}

	protected void initialize(ProcessConfigMethodMaster paramProcessConfigMethodMaster) throws WTException {
		super.initialize(paramProcessConfigMethodMaster);
		try {
			setName(paramProcessConfigMethodMaster.getName());
			setNumber(paramProcessConfigMethodMaster.getNumber());
		} catch (WTPropertyVetoException localWTPropertyVetoException) {
			throw new WTException(localWTPropertyVetoException);
		}
	}

	protected String getKeyClassName() {
		return ProcessConfigMethodMasterKey.class.getName();
	}

	public String getIdentity() {
		return getName();
	}

	protected void setToObject(Identified paramIdentified) throws WTException {
		try {
			((ProcessConfigMethodMaster) paramIdentified).setName(getName());
			((ProcessConfigMethodMaster) paramIdentified).setNumber(getNumber());
		} catch (WTPropertyVetoException localWTPropertyVetoException) {
			throw new WTException(localWTPropertyVetoException);
		}
	}
}
