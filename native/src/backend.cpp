#include "backend.h"

#include <QCoreApplication>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QRegularExpression>
#include <QSet>

Backend::Backend(bool supplied, QByteArray baseline)
    : m_baseline(std::move(baseline)), m_supplied(supplied) {
    m_process.setProgram(QCoreApplication::applicationDirPath() + "/a-la-carchy");
    m_process.setStandardErrorFile(QProcess::nullDevice());
    m_timer.setSingleShot(true);
    connect(&m_timer, &QTimer::timeout, this, [this] {
        m_aborted = true;
        m_process.kill();
    });
    connect(&m_process, &QProcess::started, this, [this] {
        if (!m_baseline.isEmpty() && m_process.write(m_baseline) != m_baseline.size()) {
            m_aborted = true;
            m_process.kill();
        }
        m_process.closeWriteChannel();
    });
    connect(&m_process, &QProcess::readyReadStandardOutput, this, &Backend::drain);
    connect(&m_process, &QProcess::errorOccurred, this, [this](QProcess::ProcessError error) {
        m_aborted = true;
        if (error == QProcess::FailedToStart)
            finish(false);
    });
    connect(&m_process, &QProcess::finished, this, [this](int code, QProcess::ExitStatus status) {
        drain();
        finish(!m_aborted && code == 0 && status == QProcess::NormalExit && accept());
    });
}

Backend::~Backend() {
    m_process.disconnect(this);
    if (m_process.state() != QProcess::NotRunning) {
        m_process.kill();
        m_process.waitForFinished(1000);
    }
}

void Backend::refresh() {
    if (m_busy)
        return;
    m_busy = true;
    m_aborted = m_failed = false;
    m_reply.clear();
    m_rows.clear();
    m_catalog.clear();
    m_previousCatalog.clear();
    m_retired = 0;
    emit changed();
    if (m_supplied && (m_baseline.isEmpty() || m_baseline.size() > limit)) {
        finish(false);
        return;
    }
    QStringList args{"review"};
    if (!m_baseline.isEmpty())
        args << "--compare";
    m_process.setArguments(args);
    m_timer.start(12000);
    m_process.start();
}

void Backend::drain() {
    if (m_aborted)
        return;
    m_reply += m_process.read(limit + 1 - m_reply.size());
    if (m_reply.size() > limit) {
        m_aborted = true;
        m_process.kill();
    }
}

void Backend::finish(bool success) {
    m_timer.stop();
    m_failed = !success;
    m_busy = false;
    emit changed();
}

bool Backend::accept() {
    const QJsonObject report = QJsonDocument::fromJson(m_reply).object();
    const auto rows = report.value("rows").toArray();
    static const QRegularExpression pin("\\A[0-9a-f]{40}\\z");
    static const QRegularExpression key("\\A[a-z]+\\.[a-z0-9-]{1,64}\\z");
    if (report.value("schema").toInt() != 1 || !pin.match(report.value("catalog").toString()).hasMatch()
        || rows.isEmpty() || rows.size() > 256)
        return false;
    const bool comparing = !m_baseline.isEmpty();
    const QString previous = report.value("previousCatalog").toString();
    if (comparing && (!pin.match(previous).hasMatch() || report.value("retired").toInt(-1) < 0))
        return false;
    if (!comparing && (report.contains("previousCatalog") || report.contains("retired")))
        return false;

    QSet<QString> ids;
    QVariantList observations;
    for (const auto &entry : rows) {
        const auto row = entry.toObject();
        const QString id = row.value("id").toString();
        if (!key.match(id).hasMatch() || ids.contains(id))
            return false;
        ids.insert(id);
        for (const auto *field : {"label", "section", "value", "detail"}) {
            if (row.value(field).toString().isEmpty())
                return false;
        }
        const auto change = row.value("change").toString();
        if (comparing) {
            static const QSet<QString> changes{"Changed", "Unchanged", "New check", "Unverified"};
            if (!changes.contains(change) || (change == "New check" ? row.contains("before")
                                                                     : row.value("before").toString().isEmpty()))
                return false;
        } else if (row.contains("before") || row.contains("change")) {
            return false;
        }
        observations.append(row.toVariantMap());
    }
    m_rows = observations;
    m_catalog = report.value("catalog").toString();
    m_previousCatalog = previous;
    m_retired = report.value("retired").toInt();
    // Rescanning never moves the comparison point forward.
    if (!comparing)
        m_baseline = m_reply;
    return true;
}
