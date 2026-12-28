"""The Home Assistant platforms of the integration: one module per platform.

Home Assistant loads a platform from ``custom_components/loxone/<platform>.py``;
those files only re-export the setup of the module here. Each module sets up
its platform from the control registry (``controls/``) and registers the
platform's actions; the entity classes of a control type are in its package
``controls/<type>/``, the ones several types share are here.
"""
