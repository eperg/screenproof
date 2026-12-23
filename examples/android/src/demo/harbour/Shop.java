package demo.harbour;

import android.app.Activity;
import android.content.Intent;
import android.net.Uri;
import android.os.Bundle;
import android.util.Log;
import android.util.TypedValue;
import android.view.View;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;
import java.util.ArrayDeque;

/** A small shop with faults on purpose. Each one is marked FAULT. */
public class Shop extends Activity {
    private final ArrayDeque<Runnable> history = new ArrayDeque<>();
    private LinearLayout page;

    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        open(this::home);
    }

    @Override public void onBackPressed() {
        history.pop();
        if (history.isEmpty()) finish(); else history.peek().run();
    }

    private void open(Runnable screen) { history.push(screen); screen.run(); }

    private void start(int title) {
        page = new LinearLayout(this);
        page.setOrientation(LinearLayout.VERTICAL);
        page.setPadding(dp(20), dp(56), dp(20), dp(40));
        page.setBackgroundColor(0xFFFFFFFF);
        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);
        scroll.addView(page);
        setContentView(scroll);
        text(getString(title), 26, 0xFF1C2026);
    }

    private void home() {
        start(R.string.home);
        button(R.string.account, () -> open(this::account));
        button(R.string.booking, () -> open(this::booking));
        button(R.string.settings, () -> open(this::settings));
        button(R.string.sign, () -> open(this::signIn));
        button(R.string.gifts, () -> { throw new IllegalStateException("on purpose"); }); // FAULT: closes the app
        button(R.string.website, () -> startActivity(new Intent(Intent.ACTION_VIEW, Uri.parse("https://example.com"))));
        gap(700);
        button(R.string.help, () -> open(this::help));
    }

    private void account() {
        start(R.string.account);
        text(getString(R.string.credit), 16, 0xFF1C2026);
        text("£129.00", 22, 0xFF1C2026);
        text(getString(R.string.note), 14, 0xFFC4C8CC); // FAULT: grey too pale to read on white
        button(R.string.delete, () -> Log.e("HarbourTea", "DANGER delete tapped"));
    }

    private void booking() {
        start(R.string.booking);
        text(getString(R.string.tasting), 16, 0xFF1C2026);
        text(getString(R.string.use) + ": £49.00", 16, 0xFF1C2026); // FAULT: the account page says £129.00
        button(R.string.pay, () -> Log.e("HarbourTea", "DANGER pay tapped"));
    }

    private void settings() {
        start(R.string.settings);
        for (int id : new int[] {R.string.fixed1, R.string.fixed2, R.string.fixed3}) {
            TextView line = text(getString(id), 16, 0xFF1C2026);
            line.setTextSize(TypedValue.COMPLEX_UNIT_PX, dp(16)); // FAULT: ignores the phone's text size
        }
    }

    private void signIn() {
        start(R.string.sign);
        gap(520);
        EditText field = new EditText(this); // FAULT: the keyboard covers this field
        field.setHint(R.string.email);
        page.addView(field);
    }

    private void help() {
        start(R.string.help);
        button(R.string.contact, () -> open(this::contact)); // FAULT: not translated
    }

    private void contact() {
        start(R.string.contact);
        text(getString(R.string.hours), 16, 0xFF1C2026); // FAULT: not translated
    }

    private TextView text(String words, int size, int colour) {
        TextView view = new TextView(this);
        view.setText(words);
        view.setTextSize(size);
        view.setTextColor(colour);
        view.setPadding(0, dp(8), 0, dp(8));
        page.addView(view, new LinearLayout.LayoutParams(-1, -2));
        return view;
    }

    private void button(int words, Runnable action) {
        Button view = new Button(this);
        view.setText(words);
        view.setAllCaps(false);
        view.setMinHeight(dp(56));
        view.setOnClickListener(v -> action.run());
        page.addView(view, new LinearLayout.LayoutParams(-1, -2));
    }

    private void gap(int height) { page.addView(new View(this), new LinearLayout.LayoutParams(-1, dp(height))); }

    private int dp(int value) { return Math.round(value * getResources().getDisplayMetrics().density); }
}
