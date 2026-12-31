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
public class ProcessMaterialDefineMasterIdentity extends _ProcessMaterialDefineMasterIdentity {
	static final long serialVersionUID = 1L;

	public static ProcessMaterialDefineMasterIdentity newProcessMaterialDefineMasterIdentity(
			ProcessMaterialDefineMaster paramProcessMaterialDefineMaster) throws WTException {
		ProcessMaterialDefineMasterIdentity localProcessMaterialDefineMasterIdentity = new ProcessMaterialDefineMasterIdentity();
		localProcessMaterialDefineMasterIdentity.initialize(paramProcessMaterialDefineMaster);
		return localProcessMaterialDefineMasterIdentity;
	}

	protected void initialize(ProcessMaterialDefineMaster paramProcessMaterialDefineMaster) throws WTException {
		super.initialize(paramProcessMaterialDefineMaster);
		try {
			setName(paramProcessMaterialDefineMaster.getName());
			setNumber(paramProcessMaterialDefineMaster.getNumber());
		} catch (WTPropertyVetoException localWTPropertyVetoException) {
			throw new WTException(localWTPropertyVetoException);
		}
	}

	protected String getKeyClassName() {
		return ProcessMaterialDefineMasterKey.class.getName();
	}

	public String getIdentity() {
		return getName();
	}

	protected void setToObject(Identified paramIdentified) throws WTException {
		try {
			((ProcessMaterialDefineMaster) paramIdentified).setName(getName());
			((ProcessMaterialDefineMaster) paramIdentified).setNumber(getNumber());
		} catch (WTPropertyVetoException localWTPropertyVetoException) {
			throw new WTException(localWTPropertyVetoException);
		}
	}
}
