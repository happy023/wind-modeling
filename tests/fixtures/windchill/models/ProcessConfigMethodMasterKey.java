package org.example.model;

import com.ptc.windchill.annotations.metadata.GenAsPersistable;
import com.ptc.windchill.annotations.metadata.Serialization;

import wt.fc.SemanticKey;
import wt.util.WTException;

@GenAsPersistable(superClass = SemanticKey.class, serializable = Serialization.EXTERNALIZABLE_BASIC)
public class ProcessConfigMethodMasterKey extends _ProcessConfigMethodMasterKey {
	static final long serialVersionUID = 1L;

	public static ProcessConfigMethodMasterKey newProcessConfigMethodMasterKey(String paramString) throws WTException {
		ProcessConfigMethodMasterKey localProcessConfigMethodMasterKey = new ProcessConfigMethodMasterKey();
		localProcessConfigMethodMasterKey.initialize(paramString);
		return localProcessConfigMethodMasterKey;
	}

	protected void initialize(String paramString) throws WTException {
		super.initialize(paramString);
	}
}
