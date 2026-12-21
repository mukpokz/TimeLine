from PySide6.QtWidgets import QWidget,QVBoxLayout,QLineEdit,QSizePolicy,QScrollArea
from ui_common import label


def text_field(placeholder="",secret=False):
    field=QLineEdit()
    field.setObjectName("authField")
    field.setFixedHeight(46)
    field.setPlaceholderText(placeholder)
    if secret:
        field.setEchoMode(QLineEdit.EchoMode.Password)
        field.setMaxLength(128)
    return field


def form_field(title,field):
    block=QWidget()
    block.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Fixed)
    layout=QVBoxLayout(block)
    layout.setContentsMargins(0,0,0,0)
    layout.setSpacing(6)
    caption=label(title)
    caption.setBuddy(field)
    field.setAccessibleName(title)
    caption.setMinimumHeight(21)
    layout.addWidget(caption)
    layout.addWidget(field)
    block.setMinimumHeight(73)
    return block


def scroll_page(widget):
    scroll=QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFrameShape(QScrollArea.Shape.NoFrame)
    scroll.setWidget(widget)
    return scroll
