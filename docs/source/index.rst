.. SEED Platform documentation master file, created by
   sphinx-quickstart on Tue Mar  1 14:43:22 2016.
   You can adapt this file completely to your liking, but it should at least
   contain the root `toctree` directive.

Standard Energy Efficiency Data (SEED) Platform
===============================================

The Standard Energy Efficiency Data (SEED) Platform™ is a web-based application
that helps organizations easily manage data on the energy performance of large
groups of buildings. Users can combine data from multiple sources, clean and
validate it, and share the information with others. The software application
provides an easy, flexible, and cost-effective method to improve the quality
and availability of data to help demonstrate the economic and environmental
benefits of energy efficiency, to implement programs, and to target investment
activity.

The SEED application is written in Python/Django. The front end includes the legacy AngularJS application and a newer
Angular application. The back-end database is PostgreSQL with the PostGIS and TimescaleDB extensions.

The SEED web application provides both a browser-based interface for users to
upload and manage their building data, as well as a full set of APIs that app
developers can use to access these same data management functions.

Work on SEED Platform is managed by the National Laboratory of the Rockies,
with funding from the U.S. Department of Energy.


.. toctree::
   :maxdepth: 2

   getting_started
   deployment
   api
   data_model
   data_quality
   mapping
   matching
   salesforce
   modules
   developer_resources
   license
   help
   faq

Indices and tables
==================

* :ref:`genindex`
* :ref:`modindex`
* :ref:`search`
