package com.rainpoint.buybox;

import android.app.job.JobInfo;
import android.app.job.JobParameters;
import android.app.job.JobScheduler;
import android.app.job.JobService;
import android.content.ComponentName;
import android.content.Context;

/** Uygulama kapalıyken arka planda periyodik tarama (Android en az 15 dakikada bir izin verir). */
public class ScanJob extends JobService {

    static void schedule(Context c) {
        long mins = Math.max(15, Store.interval(c));
        JobInfo job = new JobInfo.Builder(1, new ComponentName(c, ScanJob.class))
                .setPeriodic(mins * 60_000L)
                .setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY)
                .setPersisted(true)
                .build();
        c.getSystemService(JobScheduler.class).schedule(job);
    }

    @Override public boolean onStartJob(JobParameters params) {
        new Thread(() -> {
            try { Scanner.scan(getApplicationContext()); }
            finally { jobFinished(params, false); }
        }).start();
        return true;
    }

    @Override public boolean onStopJob(JobParameters params) { return true; }
}
