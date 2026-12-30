package com.spica.spica;

import android.app.Activity;
import android.net.Uri;
import android.os.Bundle;
import android.widget.MediaController;
import android.widget.VideoView;

import java.io.File;

public class SpicaVideoActivity extends Activity {
    @Override
    protected void onCreate(Bundle state) {
        super.onCreate(state);

        String path = getIntent().getStringExtra("path");
        if (path == null || !new File(path).isFile()) {
            finish();
            return;
        }

        VideoView video = new VideoView(this);
        MediaController controls = new MediaController(this);
        controls.setAnchorView(video);
        video.setMediaController(controls);
        video.setVideoURI(Uri.fromFile(new File(path)));
        setContentView(video);
        video.setOnPreparedListener(player -> video.start());
    }
}
