// Preloader removal
        window.addEventListener('load', function() {
            setTimeout(function() {
                const preloader = document.getElementById('preloader');
                preloader.style.opacity = '0';
                setTimeout(function() {
                    preloader.style.display = 'none';
                }, 500);
            }, 1500);
        });

        // Set default dates for filters
        document.addEventListener('DOMContentLoaded', function() {
            const today = new Date();
            const lastMonth = new Date();
            lastMonth.setMonth(today.getMonth() - 1);
            
            document.getElementById('toDate').valueAsDate = today;
            document.getElementById('fromDate').valueAsDate = lastMonth;
        });

        // // Table row click handler
        // document.querySelectorAll('.reports-table tbody tr').forEach(row => {
        //     row.addEventListener('click', function(e) {
        //         if (!e.target.classList.contains('action-btn')) {
        //             alert('In a real implementation, this would open the full report details.');
        //         }
        //     });
        // });

        // Pagination button handler
        document.querySelectorAll('.page-btn').forEach(btn => {
            btn.addEventListener('click', function() {
                document.querySelector('.page-btn.active').classList.remove('active');
                this.classList.add('active');
            });
        });

        // Filter button handler
        document.querySelector('.filter-btn').addEventListener('click', function() {
            const fromDate = document.getElementById('fromDate').value;
            const toDate = document.getElementById('toDate').value;
            
            if (!fromDate || !toDate) {
                alert('Please select both date ranges');
                return;
            }
            
        });

        document.addEventListener("DOMContentLoaded", () => {
    document.getElementById("auditLogsBtn").addEventListener("click", () => {
        window.location.href = "/audit-logs/";
    });

    document.getElementById("unassignedReportsBtn").addEventListener("click", () => {
        window.location.href = "/unassigned-reports/";
    });

    document.getElementById("listAuditorsBtn").addEventListener("click", () => {
        window.location.href = "/auditors/";
    });

    document.getElementById("anonReportsBtn").addEventListener("click", () => {
        window.location.href = "/anonymous-reports/";
    });

    document.getElementById("knownReportsBtn").addEventListener("click", () => {
        window.location.href = "/known-identity-reports/";
    });
});
