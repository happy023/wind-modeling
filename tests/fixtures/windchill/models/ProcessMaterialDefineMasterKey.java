package org.example.model;

import com.ptc.windchill.annotations.metadata.GenAsPersistable;
import com.ptc.windchill.annotations.metadata.Serialization;

import wt.fc.SemanticKey;
import wt.util.WTException;

@GenAsPersistable(superClass = SemanticKey.class, serializable = Serialization.EXTERNALIZABLE_BASIC)
public class ProcessMaterialDefineMasterKey extends _ProcessMaterialDefineMasterKey {
	static final long serialVersionUID = 1L;

	public static ProcessMaterialDefineMasterKey newProcessMaterialDefineMasterKey(String paramString) throws WTException {
		ProcessMaterialDefineMasterKey localProcessMaterialDefineMasterKey = new ProcessMaterialDefineMasterKey();
		localProcessMaterialDefineMasterKey.initialize(paramString);
		return localProcessMaterialDefineMasterKey;
	}

	protected void initialize(String paramString) throws WTException {
		super.initialize(paramString);
	}
}
