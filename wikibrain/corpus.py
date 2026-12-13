"""Pinned archive and passage inventory for local analysis."""

from .entries import fingerprint


def snapshot(connection):
    sources = [dict(row) for row in connection.execute(
        """SELECT id AS source_id,batch_id,path,sha256,source_class,extraction_status
           FROM sources ORDER BY id"""
    )]
    passages = [dict(row) for row in connection.execute(
        """SELECT p.id AS passage_id,p.source_id,p.line_number,p.text,s.source_class,s.sha256
           FROM passages p JOIN sources s ON s.id=p.source_id ORDER BY p.id"""
    )]
    return {"id": fingerprint({"sources": sources, "passages": passages}), "sources": sources, "passages": passages}
