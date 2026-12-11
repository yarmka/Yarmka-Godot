#!/usr/bin/env python3
"""Applies Yarmka modifications to a Godot 4.8-stable source tree.
Usage: python3 patches/apply.py /path/to/godot
Fails loudly if any expected snippet is missing."""
import sys, os, re

root = sys.argv[1]
LIB = os.path.join(root, "platform/android/java/lib")
JAVA = os.path.join(LIB, "src/main/java/org/godotengine/godot")

def rw(path, fn):
    with open(path, encoding="utf-8") as f:
        s = f.read()
    n = fn(s)
    if n == s:
        sys.exit(f"NO CHANGE (pattern missing?): {path}")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(n)
    print("patched", os.path.relpath(path, root))

def sub1(s, old, new):
    if s.count(old) != 1:
        sys.exit(f"Expected exactly 1 match, got {s.count(old)} for:\n{old}")
    return s.replace(old, new)

# 1) PiP: never finish() the activity when the PiP window is dismissed.
rw(os.path.join(JAVA, "GodotActivity.kt"), lambda s: sub1(s,
"""		if (isInPictureInPictureMode && !isFinishing) {
			// We get in this state when PiP is closed, so we terminate the activity.
			finish()
		}""",
"""		if (isInPictureInPictureMode && !isFinishing) {
			// Yarmka: keep the game alive when the PiP window is closed.
			Log.v(TAG, "PiP closed: keeping the game alive (Yarmka)")
		}"""))

# 2) Background run: do not pause/focus-out the engine and do not stop the render thread.
def gl(s):
    s = sub1(s, """		queueEvent(() -> {
			GodotLib.focusout();
			// Pause the renderer
			godotRenderer.onActivityPaused();
		});""", """		if (YarmkaConfig.KEEP_RUNNING_IN_BACKGROUND) {
			return;
		}
		queueEvent(() -> {
			GodotLib.focusout();
			// Pause the renderer
			godotRenderer.onActivityPaused();
		});""")
    s = sub1(s, """	public void onActivityStopped() {
		pauseGLThread();""", """	public void onActivityStopped() {
		if (YarmkaConfig.KEEP_RUNNING_IN_BACKGROUND) {
			return;
		}
		pauseGLThread();""")
    return s
rw(os.path.join(JAVA, "GodotGLRenderView.java"), gl)

def vk(s):
    s = sub1(s, """		queueOnVkThread(() -> {
			GodotLib.focusout();
			// Pause the renderer
			mRenderer.onVkPause();
		});""", """		if (YarmkaConfig.KEEP_RUNNING_IN_BACKGROUND) {
			return;
		}
		queueOnVkThread(() -> {
			GodotLib.focusout();
			// Pause the renderer
			mRenderer.onVkPause();
		});""")
    s = sub1(s, """	public void onActivityStopped() {
		pauseRenderThread();""", """	public void onActivityStopped() {
		if (YarmkaConfig.KEEP_RUNNING_IN_BACKGROUND) {
			return;
		}
		pauseRenderThread();""")
    return s
rw(os.path.join(JAVA, "GodotVulkanRenderView.java"), vk)

# Start / stop the keep-alive foreground service from the Godot lifecycle.
def gk(s):
    s = sub1(s, """		renderView?.onActivityStarted()
		for (plugin in pluginRegistry.allPlugins) {
			plugin.onMainStart()
		}""", """		renderView?.onActivityStarted()
		if (YarmkaConfig.KEEP_RUNNING_IN_BACKGROUND) {
			org.godotengine.godot.service.YarmkaKeepAliveService.start(host.activity ?: return)
		}
		for (plugin in pluginRegistry.allPlugins) {
			plugin.onMainStart()
		}""")
    return s
rw(os.path.join(JAVA, "Godot.kt"), gk)

# New files
with open(os.path.join(JAVA, "YarmkaConfig.java"), "w", newline="\n") as f:
    f.write("""package org.godotengine.godot;

/** Yarmka runtime switches. */
public final class YarmkaConfig {
	private YarmkaConfig() {}

	/** Keep the engine loop alive when the app goes to the background / PiP. */
	public static volatile boolean KEEP_RUNNING_IN_BACKGROUND = true;
}
""")
os.makedirs(os.path.join(JAVA, "service"), exist_ok=True)
with open(os.path.join(JAVA, "service/YarmkaKeepAliveService.kt"), "w", newline="\n") as f:
    f.write("""package org.godotengine.godot.service

import android.app.Activity
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.util.Log

/** Foreground service + partial wake lock so Android does not freeze the game in the background. */
class YarmkaKeepAliveService : Service() {
	private var wakeLock: PowerManager.WakeLock? = null

	override fun onBind(intent: Intent?): IBinder? = null

	override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
		val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
		if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
			nm.createNotificationChannel(
				NotificationChannel(CHANNEL, "Game running", NotificationManager.IMPORTANCE_LOW)
			)
		}
		val builder = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
			Notification.Builder(this, CHANNEL)
		} else {
			@Suppress("DEPRECATION") Notification.Builder(this)
		}
		val notification = builder
			.setContentTitle("Game is running")
			.setSmallIcon(android.R.drawable.ic_media_play)
			.setOngoing(true)
			.build()
		try {
			if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
				startForeground(NOTIF_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK)
			} else {
				startForeground(NOTIF_ID, notification)
			}
		} catch (e: Exception) {
			Log.w(TAG, "Unable to start foreground service", e)
		}
		if (wakeLock == null) {
			val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
			wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "godot:yarmka").apply {
				setReferenceCounted(false)
				acquire()
			}
		}
		return START_STICKY
	}

	override fun onDestroy() {
		wakeLock?.let { if (it.isHeld) it.release() }
		wakeLock = null
		super.onDestroy()
	}

	companion object {
		private const val TAG = "YarmkaKeepAlive"
		private const val CHANNEL = "yarmka_keepalive"
		private const val NOTIF_ID = 7001

		@JvmStatic
		fun start(activity: Activity) {
			try {
				val i = Intent(activity, YarmkaKeepAliveService::class.java)
				if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) activity.startForegroundService(i)
				else activity.startService(i)
			} catch (e: Exception) {
				Log.w(TAG, "start failed", e)
			}
		}

		@JvmStatic
		fun stop(activity: Activity) {
			activity.stopService(Intent(activity, YarmkaKeepAliveService::class.java))
		}
	}
}
""")
print("created YarmkaConfig.java, YarmkaKeepAliveService.kt")

# Manifest: permissions + service
def manifest(s):
    s = sub1(s, """    <application>

        <!-- Records the version of the Godot library -->""", """    <uses-permission android:name="android.permission.FOREGROUND_SERVICE" />
    <uses-permission android:name="android.permission.FOREGROUND_SERVICE_MEDIA_PLAYBACK" />
    <uses-permission android:name="android.permission.WAKE_LOCK" />
    <uses-permission android:name="android.permission.POST_NOTIFICATIONS" />

    <application>

        <service
            android:name=".service.YarmkaKeepAliveService"
            android:exported="false"
            android:foregroundServiceType="mediaPlayback" />

        <!-- Records the version of the Godot library -->""")
    return s
rw(os.path.join(LIB, "src/main/AndroidManifest.xml"), manifest)

# 3) Faster import: ASTC encoder FAST instead of MEDIUM
def astc(s):
    if s.count("ASTCENC_PRE_MEDIUM") != 2:
        sys.exit("expected 2 ASTCENC_PRE_MEDIUM")
    return s.replace("const float quality = ASTCENC_PRE_MEDIUM;", "const float quality = ASTCENC_PRE_FAST;")
rw(os.path.join(root, "modules/astcenc/image_compress_astcenc.cpp"), astc)
print("ALL PATCHES APPLIED")
