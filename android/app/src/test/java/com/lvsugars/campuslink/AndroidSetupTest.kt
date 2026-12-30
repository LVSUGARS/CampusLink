package com.lvsugars.campuslink

import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class AndroidSetupTest {
    @Test fun trafficUsesElapsedTimeAndRejectsCounterResets() {
        val initial = TrafficCounters(200, 2048, 4096)
        assertEquals(TrafficRate(2200, 1024f, 2048f), TrafficCounters(2200, 4096, 8192).since(initial))
        assertNull(initial.since(initial))
        assertNull(TrafficCounters(1200, 1024, 5000).since(initial))
        assertNull(initial.since(TrafficCounters(100, -1, -1)))
    }

    @Test fun wizardValidatesNetworksAndCredentialPairs() {
        val config = CampusConfig()
        assertNull(config.networkError())
        assertNull(config.accountError())
        assertNotNull(config.copy(user = "123").accountError())
        assertNotNull(config.copy(password = "demo").accountError())
        assertNotNull(config.copy(user = "123@test", password = "demo").accountError())
        assertNull(config.copy(user = "123", password = "demo").accountError())
        assertNotNull(config.copy(allowNty = false, allowPortalFingerprint = false).networkError())
        assertNotNull(config.copy(campusId = "custom-drcom", portalHost = "invalid").networkError())
    }

    @Test fun updateRequiresANewerVersionAndTheAndroidAsset() {
        val data = JSONObject("""{"tag_name":"v1.10.0","assets":[{"name":"CampusLink-v1.10.0-Android-release-unsigned.apk"}]}""")
        assertTrue(AndroidUpdates.parse(data, "1.2.0").version.isEmpty())
        data.getJSONArray("assets").put(JSONObject().put("name", "CampusLink-v1.10.0-Android.apk"))
        val update = AndroidUpdates.parse(data, "1.2.0-debug")
        assertEquals("1.10.0", update.version)
        assertEquals("https://github.com/LVSUGARS/CampusLink/releases/download/v1.10.0/CampusLink-v1.10.0-Android.apk", update.url)
        assertTrue(AndroidUpdates.parse(data, "1.10.0-debug").version.isEmpty())
        assertTrue(AndroidUpdates.parse(data, "2.0.0").version.isEmpty())
    }
}
