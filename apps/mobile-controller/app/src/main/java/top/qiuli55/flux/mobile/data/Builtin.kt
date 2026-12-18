package top.qiuli55.flux.mobile.data

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

@Serializable
data class BuiltinOffer(
    @SerialName("model_id") val model: String,
    @SerialName("offer_id") val offer: String,
    @SerialName("price_version") val version: String,
    @SerialName("display_name") val label: String = "",
) {
    val selector get() = "flux:newapi"
}

@Serializable
internal data class BuiltinCatalog(val mock: Boolean, val personal: Boolean = false, val items: List<BuiltinOffer>)

@Serializable
internal data class PersonalGrant(@SerialName("grant_id") val id: String)

@Serializable
internal data class PersonalStatus(val bound: Boolean)
