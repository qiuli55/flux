# FE-20：release R8 混淆 / 裁剪保留规则。
#
# 说明：`:app` 当前尚未直接依赖 Room / SQLCipher / WorkManager / Hilt，
# 它们会在 FE-04、FE-19 等模块接入。这里按模块依赖提前写好规则，
# 避免后续接入时 release 包才暴露运行时崩溃；规则不改变 debug 构建。
# 官方文档：
#   kotlinx.serialization https://github.com/Kotlin/kotlinx.serialization#android
#   Room                  https://developer.android.com/training/data-storage/room
#   WorkManager           https://developer.android.com/topic/libraries/architecture/workmanager
#   Hilt                  https://dagger.dev/hilt/
#   OkHttp                https://square.github.io/okhttp/

# ---- 通用：保留注解、泛型签名与内部类（序列化/反射需要） ----
-keepattributes Signature, *Annotation*, InnerClasses, EnclosingMethod

# ---- kotlinx.serialization ----
# 序列化器由编译器插件生成，R8 全模式下需要保留 Companion / serializer()。
-dontnote kotlinx.serialization.**
-keepclassmembers class kotlinx.serialization.json.** {
    *** Companion;
}
-keepclasseswithmembers class kotlinx.serialization.json.** {
    kotlinx.serialization.KSerializer serializer(...);
}
# 本仓库 DTO 的包名根；新增模块时无需重复写规则。
-keepclassmembers class top.qiuli55.flux.mobile.** {
    *** Companion;
}
-keepclasseswithmembers class top.qiuli55.flux.mobile.** {
    kotlinx.serialization.KSerializer serializer(...);
}
-keep,includedescriptorclasses class top.qiuli55.flux.mobile.**$$serializer { *; }
# 兼容 @Serializable 且包名不在上面的情况。
-keepclassmembers @kotlinx.serialization.Serializable class * {
    *** Companion;
}
-keepclasseswithmembers @kotlinx.serialization.Serializable class * {
    kotlinx.serialization.KSerializer serializer(...);
}

# ---- Room（FE-04 接入） ----
# Room 生成的实现类通过反射按类名查找；实体字段名参与 SQL。
-keep class * extends androidx.room.RoomDatabase { <init>(); }
-keep @androidx.room.Entity class * { *; }
-keep @androidx.room.Dao interface * { *; }
-keepclassmembers @androidx.room.Entity class * { <fields>; }
-dontwarn androidx.room.paging.**

# ---- SQLCipher（FE-04 接入） ----
# sqlcipher-android 的 JNI 入口与 native 方法不能被改名或裁剪。
-keep class net.zetetic.database.** { *; }
-keep class net.sqlcipher.** { *; }
-keepclasseswithmembernames class net.zetetic.database.** {
    native <methods>;
}
-dontwarn net.zetetic.database.**
-dontwarn net.sqlcipher.**

# ---- WorkManager（FE-19 接入） ----
# Worker 由系统按类名反射实例化，必须保留构造函数。
-keep class * extends androidx.work.ListenableWorker {
    public <init>(android.content.Context, androidx.work.WorkerParameters);
}
-keep class * extends androidx.work.Worker {
    public <init>(android.content.Context, androidx.work.WorkerParameters);
}
-keep class * extends androidx.work.CoroutineWorker {
    public <init>(android.content.Context, androidx.work.WorkerParameters);
}
-keep class * implements androidx.work.WorkerFactory { *; }
-dontwarn androidx.work.**

# ---- Hilt / Dagger（FE-00 起逐步接入） ----
# 生成组件与 @Inject 成员由反射/生成代码访问。
-keep,allowobfuscation @interface dagger.hilt.android.AndroidEntryPoint
-keep,allowobfuscation @interface dagger.hilt.android.HiltAndroidApp
-keep class * extends dagger.hilt.internal.GeneratedComponent { *; }
-keepclassmembers class * {
    @javax.inject.Inject <init>(...);
    @javax.inject.Inject <fields>;
    @javax.inject.Inject <methods>;
}
-dontwarn dagger.hilt.**

# ---- OkHttp / Okio ----
# OkHttp 自带 consumer rules；这里补上可选平台实现的缺失告警。
-dontwarn okhttp3.**
-dontwarn okio.**
-dontwarn org.conscrypt.**
-dontwarn org.bouncycastle.**
-dontwarn org.openjsse.**
-keepnames class okhttp3.internal.publicsuffix.PublicSuffixDatabase
