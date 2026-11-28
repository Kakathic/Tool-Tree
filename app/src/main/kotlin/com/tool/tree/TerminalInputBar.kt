package com.tool.tree

import android.content.Context
import android.view.KeyEvent
import android.view.inputmethod.InputMethodManager
import android.view.View
import android.widget.EditText
import com.termux.view.TerminalView

class TerminalInputBar(
    pager: TerminalSwipePager,
    private val edit: EditText,
    sendButton: View,
    private val terminalView: TerminalView
) {
    init {
        // Ô nhập nhiều dòng: Enter của bàn phím ảo xuống dòng, gửi bằng nút Gửi.
        // Bàn phím cứng: Enter gửi, Shift+Enter xuống dòng.
        sendButton.setOnClickListener { send() }
        edit.setOnKeyListener { _, keyCode, event ->
            val hardware = event.device?.isVirtual == false
            if (keyCode == KeyEvent.KEYCODE_ENTER && hardware && !event.isShiftPressed) {
                if (event.action == KeyEvent.ACTION_DOWN) send()
                true
            } else {
                false
            }
        }
        pager.onPageChanged = { page ->
            if (page == TerminalSwipePager.PAGE_INPUT) focusInput() else terminalView.requestFocus()
        }
    }

    private fun send() {
        val session = terminalView.currentSession
        if (session == null) return
        val text = edit.text.toString()
        if (text.isNotEmpty()) {
            val emulator = session.emulator
            if (emulator != null) emulator.paste(text) else session.write(text)
        }
        session.write("\r")
        edit.setText("")
        edit.requestFocus()
    }

    private fun focusInput() {
        edit.requestFocus()
        edit.post {
            val imm = edit.context.getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager
            imm.showSoftInput(edit, InputMethodManager.SHOW_IMPLICIT)
        }
    }
}
