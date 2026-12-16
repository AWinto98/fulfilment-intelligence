"""Local Streamlit host. Only explicit component triggers can invoke the offline agent."""
import os
from pathlib import Path

import streamlit as st

from app.backend import Client, Unavailable
from app.state import build

HERE = Path(__file__).parent
st.set_page_config(page_title='Fulfilment', layout='wide')
st.html("""<style>
[data-testid="stHeader"],[data-testid="stToolbar"] {display:none}
.stMainBlockContainer {padding:0!important; max-width:none!important}
.stApp {background:white}
</style>""", unsafe_allow_javascript=False)


def assets(extension):
    return '\n'.join((HERE / f'{name}.{extension}').read_text() for name in ('dispatch', 'workspace'))


workspace = st.components.v2.component('fulfilment_workspace', html='<div id="workspace"></div>',
                                       css=assets('css'), js=assets('js'))


def receive():
    # A repeated action can return identical data. Acknowledge it so the UI unlocks.
    st.session_state.revision = st.session_state.get("revision", 0) + 1
    st.session_state.pending = st.session_state.workspace.request


session = st.session_state.setdefault('morning', {})
try:
    client = Client(f"http://127.0.0.1:{int(os.getenv('API_PORT', '8011'))}")
    data = build(client, session, st.session_state.pop('pending', {}) or {},
                 synthetic_only=os.getenv('UI_SYNTHETIC_ONLY') == '1')
except (Unavailable, ValueError):
    session.clear()
    data = {'error': 'Morning data unavailable. Check the local operations API and retry.'}
data['revision'] = st.session_state.get('revision', 0)
workspace(key='workspace', data=data, on_request_change=receive)
